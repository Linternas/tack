"""Optional trusted Autonomy installation. Project directories are data only."""
import importlib.util
from pathlib import Path
import sys

from .projects import projects, resolve
from .store import BoardError


def attach(server):
    base = Path.home() / ".local/lib/tack-autonomy"
    package = (base / "current" / "autonomy").resolve()
    if not package.is_relative_to(base.resolve()) or not (package / "workspaces.py").is_file():
        return
    spec = importlib.util.spec_from_file_location("_tack_autonomy", package / "__init__.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    from _tack_autonomy.workspaces import Hub

    def lookup(workspace):
        try:
            return resolve(workspace)
        except BoardError as error:
            raise ValueError(str(error)) from error

    server.hub = Hub(lookup, projects, server.project)
