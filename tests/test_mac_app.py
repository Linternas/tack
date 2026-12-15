from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import patch

from agent_work import mac_app
from agent_work.store import BoardError


class MacAppTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.target = self.home / "Applications/Tack.app"
        launcher = self.home / ".local/bin/tack"
        launcher.parent.mkdir(parents=True)
        launcher.touch(mode=0o755)
        self.project = {"id": "example", "workspace": str(self.home)}

    def test_existing_dock_entry(self):
        target = self.home / "My Apps/Tack.app"
        tile = {"tile-data": {"file-data": {"_CFURLString": target.as_uri() + "/"}}}
        with patch.object(mac_app, "_run", return_value=plistlib.dumps({"persistent-apps": [tile]})) as run:
            self.assertFalse(mac_app._pin(target))
            run.assert_called_once()

    def test_refuses_other_bundle(self):
        self.target.mkdir(parents=True)
        with patch.object(sys, "platform", "darwin"), patch.object(Path, "home", return_value=self.home), \
                patch.object(mac_app, "_build") as build, self.assertRaises(BoardError):
            mac_app.install(self.project, 8788)
        build.assert_not_called()

    @unittest.skipUnless(sys.platform == "darwin", "renamex_np is macOS specific")
    def test_rollback_on_dock_error(self):
        def fake_build(folder, project, port):
            path = folder / "Tack.app"
            (path / "Contents").mkdir(parents=True)
            info = {"CFBundleIdentifier": mac_app.IDENTIFIER, "port": port}
            (path / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
            return path

        with patch.object(Path, "home", return_value=self.home), \
                patch.object(mac_app, "_build", side_effect=fake_build), \
                patch.object(mac_app, "_pin", side_effect=BoardError("failed")) as pin:
            mac_app.install(self.project, 8788, dock=False)
            pin.assert_not_called()
            with self.assertRaises(BoardError):
                mac_app.install(self.project, 8789)
            self.assertEqual(plistlib.loads((self.target / "Contents/Info.plist").read_bytes())["port"], 8788)
