#!/usr/bin/env python3
"""Bump or validate synchronized version numbers across the monorepo."""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
PYPROJECT_VERSION_RE = re.compile(r'^(version\s*=\s*)"([^"]+)"', re.MULTILINE)
CONFIG_XML_VERSION_RE = re.compile(r'(<widget\b[^>]*\bversion=")([^"]+)(")')


def normalize_version(raw: str) -> str:
    """Normalize optional leading 'v' and validate strict X.Y.Z SemVer (Tizen compatible)."""
    cleaned = raw.strip()
    if cleaned.startswith("v"):
        cleaned = cleaned[1:]
    if not SEMVER_RE.match(cleaned):
        raise ValueError(f"Invalid version {raw!r}: expected X.Y.Z (e.g. 0.2.1)")
    return cleaned


def _paths(root: Path) -> dict[str, Path]:
    return {
        "manifest": root / "custom_components" / "samsung_tizen_local" / "manifest.json",
        "pyproject": root / "pyproject.toml",
        "config_xml": root / "tv-agent" / "config.xml",
        "repository": root / "apps2samsung" / "repository.json",
    }


def read_versions(*, root: Path = ROOT_DIR) -> dict[str, str]:
    """Read current versions from manifest.json, pyproject.toml, config.xml, and repository.json."""
    files = _paths(root)
    manifest_data = json.loads(files["manifest"].read_text(encoding="utf-8"))
    pyproject_text = files["pyproject"].read_text(encoding="utf-8")
    pyproject_match = PYPROJECT_VERSION_RE.search(pyproject_text)
    if pyproject_match is None:
        raise ValueError(f"Could not find version in {files['pyproject']}")
    xml_root = ET.fromstring(files["config_xml"].read_text(encoding="utf-8"))
    xml_version = str(xml_root.attrib.get("version") or "")
    repo_data = json.loads(files["repository"].read_text(encoding="utf-8"))
    providers = repo_data.get("providers") or []
    repo_version = str(providers[0].get("version") or "") if providers else ""
    return {
        "manifest": str(manifest_data.get("version") or ""),
        "pyproject": pyproject_match.group(2),
        "config_xml": xml_version,
        "repository": repo_version,
    }


def check_versions(*, expected_tag: str | None = None, root: Path = ROOT_DIR) -> str:
    """Verify all 4 files share the same X.Y.Z version (and match expected_tag if provided)."""
    versions = read_versions(root=root)
    unique = set(versions.values())
    if len(unique) != 1:
        raise ValueError(f"Version mismatch across repo files: {versions}")
    current = next(iter(unique))
    normalize_version(current)
    if expected_tag is not None:
        expected = normalize_version(expected_tag)
        if current != expected:
            raise ValueError(
                f"Release tag {expected_tag!r} ({expected}) does not match repo version {current!r}"
            )
    return current


def bump_versions(new_version: str, *, root: Path = ROOT_DIR) -> dict[str, str]:
    """Update all 4 versioned files atomically to the validated X.Y.Z version."""
    version = normalize_version(new_version)
    files = _paths(root)

    manifest_data = json.loads(files["manifest"].read_text(encoding="utf-8"))
    manifest_data["version"] = version
    files["manifest"].write_text(json.dumps(manifest_data, indent=2) + "\n", encoding="utf-8")

    pyproject_text = files["pyproject"].read_text(encoding="utf-8")
    updated_pyproject, count = PYPROJECT_VERSION_RE.subn(
        rf'\g<1>"{version}"', pyproject_text, count=1
    )
    if count != 1:
        raise ValueError(f"Failed to update version in {files['pyproject']}")
    files["pyproject"].write_text(updated_pyproject, encoding="utf-8")

    xml_text = files["config_xml"].read_text(encoding="utf-8")
    updated_xml, xml_count = CONFIG_XML_VERSION_RE.subn(rf"\g<1>{version}\g<3>", xml_text, count=1)
    if xml_count != 1:
        raise ValueError(f"Failed to update widget version in {files['config_xml']}")
    ET.fromstring(updated_xml)
    files["config_xml"].write_text(updated_xml, encoding="utf-8")

    repo_data = json.loads(files["repository"].read_text(encoding="utf-8"))
    for provider in repo_data.get("providers") or []:
        if isinstance(provider, dict) and "version" in provider:
            provider["version"] = version
    files["repository"].write_text(json.dumps(repo_data, indent=2) + "\n", encoding="utf-8")

    return read_versions(root=root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bump or validate monorepo version numbers")
    parser.add_argument(
        "version",
        nargs="?",
        help="New X.Y.Z version (or vX.Y.Z) to write to all 4 versioned files",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify all 4 versioned files match (do not modify files)",
    )
    parser.add_argument(
        "--tag",
        default=None,
        help="Expected git tag (e.g. v0.2.1) when running with --check",
    )
    args = parser.parse_args(argv)

    try:
        if args.check:
            current = check_versions(expected_tag=args.tag)
            print(json.dumps({"ok": True, "version": current, "tag": args.tag}))
            return 0
        if not args.version:
            parser.error("Provide a version (e.g. 0.2.1) or pass --check")
        updated = bump_versions(args.version)
        print(json.dumps({"ok": True, "versions": updated}, indent=2))
        return 0
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
