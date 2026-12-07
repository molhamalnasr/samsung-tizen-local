"""Namespace bootstrap allowing standalone CLIs to import adapters without HA/voluptuous."""

from __future__ import annotations

import sys
import types
from pathlib import Path

COMPONENT_DIR = Path(__file__).resolve().parent.parent / "custom_components" / "samsung_tizen_local"


def install_adapter_namespace() -> None:
    """Register namespace stubs for custom_components.samsung_tizen_local."""
    if "custom_components" not in sys.modules:
        cc = types.ModuleType("custom_components")
        cc.__path__ = [str(COMPONENT_DIR.parent)]
        sys.modules["custom_components"] = cc
    if "custom_components.samsung_tizen_local" not in sys.modules:
        pkg = types.ModuleType("custom_components.samsung_tizen_local")
        pkg.__path__ = [str(COMPONENT_DIR)]
        sys.modules["custom_components.samsung_tizen_local"] = pkg
