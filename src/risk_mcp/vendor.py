"""Loads the three source projects side by side.

Each of them is a repository whose Python package is called `src`, with absolute imports such as
`from src.common import ...`. Three packages with one name cannot be installed together: the last one wins.
So each project is imported in isolation: its root goes on `sys.path`, its modules are imported, and then every
`src*` entry is taken out of `sys.modules` and kept here. The code itself runs unchanged.
"""
from __future__ import annotations

import importlib
import sys
import threading
from pathlib import Path
from types import ModuleType

from mcp.server.mcpserver.exceptions import ToolError

from .config import ROOT, load_config

_lock = threading.RLock()
_modules: dict[str, dict[str, ModuleType]] = {}


def root(project: str) -> Path:
    return ROOT / load_config()["vendor"][project]["root"]


def _pop_src() -> dict[str, ModuleType]:
    return {k: sys.modules.pop(k) for k in list(sys.modules) if k == "src" or k.startswith("src.")}


def module(project: str, name: str) -> ModuleType:
    """Import `src.<name>` of one source project, e.g. module("credit", "npv")."""
    full = f"src.{name}"
    with _lock:
        own = _modules.setdefault(project, {})
        if full in own:
            return own[full]
        if not (root(project) / "src").is_dir():
            raise ToolError(f"The {project} project is not checked out. Run: git submodule update --init")
        outside, path_before = _pop_src(), list(sys.path)
        sys.modules.update(own)
        sys.path.insert(0, str(root(project)))
        try:
            return importlib.import_module(full)
        finally:
            own.update(_pop_src())
            sys.modules.update(outside)
            sys.path[:] = path_before


def artifact(project: str, relative: str) -> Path:
    """Path of a data or model file built by a source project; a clear error when it has not been built."""
    p = root(project) / relative
    if not p.exists():
        raise ToolError(f"Server set-up is incomplete: {relative} of the {project} project is missing. "
                        "This cannot be fixed by changing the arguments; the server owner must run `make artifacts`.")
    return p
