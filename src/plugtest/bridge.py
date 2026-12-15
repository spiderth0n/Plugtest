"""Access to the standalone host bridge script shipped in templates/bridge/."""

from __future__ import annotations

import importlib.util
import sys
from importlib import resources
from pathlib import Path
from types import ModuleType


def bridge_script_path() -> Path:
    return Path(str(resources.files("plugtest").joinpath("templates", "bridge", "plugtest_bridge.py")))


def load_bridge_module() -> ModuleType:
    name = "plugtest_host_bridge"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, bridge_script_path())
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod
