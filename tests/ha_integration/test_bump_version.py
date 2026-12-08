"""Tests for scripts/bump_version.py version sync and release tag guard."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import bump_version  # noqa: E402


def _make_temp_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    for rel in (
        "custom_components/samsung_tizen_local/manifest.json",
        "pyproject.toml",
        "tv-agent/config.xml",
        "apps2samsung/repository.json",
    ):
        src = REPO_ROOT / rel
        dst = repo / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    return repo


def test_bump_and_check_versions(tmp_path: Path) -> None:
    repo = _make_temp_repo(tmp_path)
    updated = bump_version.bump_versions("v0.2.1", root=repo)
    assert updated == {
        "manifest": "0.2.1",
        "pyproject": "0.2.1",
        "config_xml": "0.2.1",
        "repository": "0.2.1",
    }
    assert bump_version.check_versions(expected_tag="v0.2.1", root=repo) == "0.2.1"


def test_check_versions_rejects_mismatch_and_invalid_semver(tmp_path: Path) -> None:
    repo = _make_temp_repo(tmp_path)
    with pytest.raises(ValueError, match="does not match repo version"):
        bump_version.check_versions(expected_tag="v9.9.9", root=repo)
    with pytest.raises(ValueError, match="Invalid version"):
        bump_version.bump_versions("0.2", root=repo)
