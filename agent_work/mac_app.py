"""Build and install the optional macOS dashboard launcher."""
import ctypes
import json
import os
from pathlib import Path
import plistlib
import pwd
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit

from .store import BoardError

IDENTIFIER = "com.linternas.tack"
SOURCE = Path(__file__).with_name("macos")


def _run(*args):
    result = subprocess.run(args, capture_output=True)
    if result.returncode:
        detail = result.stderr.decode(errors="replace").strip()
        raise BoardError(f"{Path(args[0]).name} 실행 실패: {detail[:800]}")
    return result.stdout


def _build(folder, project, port):
    app = folder / "Tack.app"
    contents = app / "Contents"
    resources = contents / "Resources"
    binary = contents / "MacOS/Tack"
    binary.parent.mkdir(parents=True)
    resources.mkdir()
    info = {
        "CFBundleIdentifier": IDENTIFIER,
        "CFBundleName": "Tack",
        "CFBundleExecutable": "Tack",
        "CFBundlePackageType": "APPL",
        "CFBundleIconFile": "Tack.icns",
        "CFBundleVersion": "1",
        "CFBundleShortVersionString": "1.0",
        "NSHighResolutionCapable": True,
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
    }
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    config = dict(workspace=str(project["workspace"]), project=project["id"], port=port)
    (resources / "Server.json").write_text(json.dumps(config), encoding="utf-8")
    cache = folder / "cache"
    _run("/usr/bin/xcrun", "swiftc", "-O", "-swift-version", "5", "-module-cache-path", cache,
         SOURCE / "main.swift", SOURCE / "Dashboard.swift", "-o", binary)
    icons = folder / "Tack.iconset"
    icons.mkdir()
    _run("/usr/bin/xcrun", "swift", "-module-cache-path", cache, SOURCE / "Icon.swift", icons)
    _run("/usr/bin/iconutil", "-c", "icns", icons, "-o", resources / "Tack.icns")
    _run("/usr/bin/codesign", "--force", "--sign", "-", "--identifier", IDENTIFIER, app)
    _run("/usr/bin/codesign", "--verify", "--strict", app)
    return app


def _pin(app):
    # Read through cfprefsd, then append a single tile without rewriting other preferences.
    prefs = plistlib.loads(_run("/usr/bin/defaults", "export", "com.apple.dock", "-"))
    for tile in prefs.get("persistent-apps", []):
        data = tile.get("tile-data", {})
        url = data.get("file-data", {}).get("_CFURLString", "")
        if url and Path(unquote(urlsplit(url).path)).resolve() == app.resolve():
            return False
    entry = {"tile-type": "file-tile", "tile-data": {
        "file-data": {"_CFURLString": app.as_uri() + "/", "_CFURLStringType": 15},
        "file-label": "Tack", "bundle-identifier": IDENTIFIER, "file-type": 41,
    }}
    _run("/usr/bin/defaults", "write", "com.apple.dock", "persistent-apps", "-array-add",
         plistlib.dumps(entry).decode())
    subprocess.run(["/usr/bin/killall", "-u", pwd.getpwuid(os.getuid()).pw_name, "Dock"], capture_output=True)
    return True


def _check_target(path):
    if not path.is_symlink() and not path.exists():
        return
    if not path.is_symlink() and path.is_dir():
        try:
            info = plistlib.loads((path / "Contents/Info.plist").read_bytes())
            if isinstance(info, dict) and info.get("CFBundleIdentifier") == IDENTIFIER:
                return
        except (OSError, plistlib.InvalidFileException):
            pass
    raise BoardError(f"기존 앱을 덮어쓸 수 없습니다: {path}")


def _swap(left, right):
    # RENAME_SWAP atomically exchanges two nonempty directories on macOS.
    rename = ctypes.CDLL(None, use_errno=True).renamex_np
    if rename(os.fsencode(left), os.fsencode(right), 0x00000002):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(right))


def install(project, port, dock=True):
    if sys.platform != "darwin":
        raise BoardError("Tack.app 설치는 macOS에서만 지원합니다.")
    if not 1 <= port <= 65535:
        raise BoardError("포트는 1~65535 사이여야 합니다.")
    home = Path.home()
    if not os.access(home / ".local/bin/tack", os.X_OK):
        raise BoardError("먼저 tack setup으로 CLI를 설치하세요.")
    target = home / "Applications/Tack.app"
    target.parent.mkdir(exist_ok=True)
    _check_target(target)
    with tempfile.TemporaryDirectory(prefix=".tack-", dir=target.parent) as temp:
        staged = _build(Path(temp), project, port)
        _check_target(target)
        replaced = target.exists()
        if replaced:
            _swap(staged, target)
        else:
            staged.rename(target)
        try:
            added = _pin(target) if dock else False
        except BaseException:
            if replaced:
                _swap(staged, target)
            else:
                target.rename(staged)
            raise
    return {"app": str(target), "project": project["id"], "port": port, "dock_added": added}
