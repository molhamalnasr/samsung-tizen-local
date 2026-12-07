"""Tests for scripts/build_wgt.py packaging and validation."""

from __future__ import annotations

import json
import shutil
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
TV_AGENT_SRC = Path(__file__).resolve().parents[2] / "tv-agent"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_wgt  # noqa: E402


def test_build_wgt_package(tmp_path: Path) -> None:
    agent_copy = tmp_path / "tv-agent"
    shutil.copytree(TV_AGENT_SRC, agent_copy)
    # Remove any pre-existing local config or icons inside temp copy
    (agent_copy / "config.local.json").unlink(missing_ok=True)
    out_wgt = tmp_path / "dist" / "agent.wgt"
    cfg_out = agent_copy / "config.local.json"

    res = build_wgt.build_wgt(
        allow_ips=["192.168.1.50"],
        boot_attrs=True,
        out_path=out_wgt,
        config_out_path=cfg_out,
        tv_agent_dir=agent_copy,
    )

    assert out_wgt.exists()
    assert cfg_out.exists()
    assert res["boot_attrs"] is True

    cfg = json.loads(cfg_out.read_text(encoding="utf-8"))
    assert len(cfg["token"]) == 64
    assert "192.168.1.50" in cfg["allowed_ips"]
    assert "127.0.0.1" in cfg["allowed_ips"]

    with zipfile.ZipFile(out_wgt, "r") as zf:
        names = set(zf.namelist())
        assert {
            "config.xml",
            "index.html",
            "icon.png",
            "icon_16b9.png",
            "service/entry.js",
            "service/agent.js",
            "service/ws.js",
            "service/watcher.js",
            "service/config.local.json",
        }.issubset(names)

        xml_bytes = zf.read("config.xml")
        root = ET.fromstring(xml_bytes.decode("utf-8"))
        assert root.tag.endswith("widget")
        assert b'on-boot="true"' in xml_bytes
        assert b"http://tizen.org/category/service" in xml_bytes
        assert zf.read("icon.png").startswith(b"\x89PNG\r\n\x1a\n")


def test_build_generic_wgt_has_no_secrets(tmp_path: Path) -> None:
    agent_copy = tmp_path / "tv-agent"
    shutil.copytree(TV_AGENT_SRC, agent_copy)
    (agent_copy / "config.local.json").unlink(missing_ok=True)
    out_wgt = tmp_path / "dist" / "agent-generic.wgt"

    res = build_wgt.build_wgt(
        allow_ips=None,
        boot_attrs=True,
        generic=True,
        out_path=out_wgt,
        tv_agent_dir=agent_copy,
    )

    assert res["generic"] is True
    assert res["config_path"] is None
    assert not (agent_copy / "config.local.json").exists()
    with zipfile.ZipFile(out_wgt, "r") as zf:
        names = set(zf.namelist())
        assert "service/config.local.json" not in names
        assert {
            "config.xml",
            "index.html",
            "icon.png",
            "icon_16b9.png",
            "service/agent.js",
        }.issubset(names)
