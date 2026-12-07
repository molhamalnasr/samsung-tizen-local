#!/usr/bin/env python3
"""Build and package the Samsung Tizen Local Agent (.wgt) widget."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import secrets
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
TV_AGENT_DIR = ROOT_DIR / "tv-agent"
DEFAULT_DIST_WGT = ROOT_DIR / "dist" / "samsung-tizen-local-agent.wgt"
DEFAULT_LOCAL_CFG = TV_AGENT_DIR / "config.local.json"

FORBIDDEN_ES5_PATTERNS = [
    (re.compile(r"\b(?:const|let)\s+"), "const/let declaration"),
    (re.compile(r"=>"), "arrow function"),
    (re.compile(r"`"), "template literal"),
    (re.compile(r"\basync\s+function\b|\bawait\s+"), "async/await"),
    (re.compile(r"\btimingSafeEqual\b"), "crypto.timingSafeEqual (Node >= 6.6)"),
    (re.compile(r"Object\.(?:values|entries)\b"), "Object.values/entries (Node >= 7)"),
    (re.compile(r"\.\b(?:startsWith|endsWith|includes)\s*\("), "ES6 string/array helper"),
]


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", crc)


def make_solid_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """Create a minimal valid RGBA PNG image using stdlib zlib."""
    r, g, b = rgb
    pixel = bytes([r, g, b, 255])
    row = b"\x00" + (pixel * width)
    # Compress row chunks cleanly without holding huge uncompressed buffers for 1920x1080
    compressor = zlib.compressobj(level=6)
    compressed_parts = [compressor.compress(row) for _ in range(height)]
    compressed_parts.append(compressor.flush())
    idat = b"".join(compressed_parts)
    ihdr = struct.pack("!IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def check_es5_compatibility(service_dir: Path) -> list[str]:
    """Validate that service/*.js adheres to Node v4.4.3 ES5 constraints."""
    errors: list[str] = []
    for js_file in sorted(service_dir.glob("*.js")):
        text = js_file.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith("//"):
                continue
            for pattern, label in FORBIDDEN_ES5_PATTERNS:
                if pattern.search(line):
                    errors.append(f"{js_file.name}:{lineno}: forbidden {label}")
            if (
                "Buffer.from(" in line
                and "typeof Buffer.from" not in line
                and js_file.name != "ws.js"
            ):
                errors.append(f"{js_file.name}:{lineno}: unguarded Buffer.from(")
            if (
                "Buffer.alloc(" in line
                and "typeof Buffer.alloc" not in line
                and js_file.name != "ws.js"
            ):
                errors.append(f"{js_file.name}:{lineno}: unguarded Buffer.alloc(")
    return errors


def validate_config_xml(xml_text: str) -> None:
    """Validate config.xml well-formedness and required Tizen elements."""
    root = ET.fromstring(xml_text)
    if not root.tag.endswith("widget"):
        raise ValueError("config.xml root must be <widget>")
    service_nodes = [el for el in root.iter() if el.tag.endswith("service")]
    if not service_nodes:
        raise ValueError("config.xml missing <tizen:service>")


def apply_boot_attrs(xml_text: str) -> str:
    """Optionally add auto-restart='true' on-boot='true' to <tizen:service>."""
    return re.sub(
        r'<tizen:service(\s+id="[^"]+")>',
        r'<tizen:service\1 auto-restart="true" on-boot="true">',
        xml_text,
        count=1,
    )


def build_wgt(
    *,
    allow_ips: list[str] | None = None,
    port: int = 8765,
    error_port: int = 8766,
    token: str | None = None,
    boot_attrs: bool = False,
    generic: bool = False,
    out_path: Path = DEFAULT_DIST_WGT,
    config_out_path: Path = DEFAULT_LOCAL_CFG,
    tv_agent_dir: Path = TV_AGENT_DIR,
) -> dict[str, object]:
    """Build config.local.json (unless generic=True), icons if absent, and package the .wgt."""
    service_dir = tv_agent_dir / "service"
    es5_errors = check_es5_compatibility(service_dir)
    if es5_errors:
        raise ValueError("ES5 validation failed:\n" + "\n".join(es5_errors))

    xml_text = (tv_agent_dir / "config.xml").read_text(encoding="utf-8")
    if boot_attrs:
        xml_text = apply_boot_attrs(xml_text)
    validate_config_xml(xml_text)

    runtime_cfg: dict[str, object] | None = None
    normalized_ips: list[str] = []
    final_token = ""
    if not generic:
        existing_cfg: dict[str, object] = {}
        if config_out_path.exists():
            try:
                existing_cfg = json.loads(config_out_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                existing_cfg = {}

        final_token = token or str(existing_cfg.get("token") or "")
        if not final_token or final_token.startswith("REPLACE_WITH") or len(final_token) < 16:
            final_token = secrets.token_hex(32)

        for ip in allow_ips or ["127.0.0.1"]:
            cleaned = ip.strip()
            if cleaned and cleaned not in normalized_ips:
                normalized_ips.append(cleaned)
        if "127.0.0.1" not in normalized_ips:
            normalized_ips.append("127.0.0.1")

        runtime_cfg = {
            "port": port,
            "error_port": error_port,
            "token": final_token,
            "allowed_ips": normalized_ips,
            "poll_interval_ms": 1000,
            "rest_base_url": "http://127.0.0.1:8001",
            "max_ws_clients": 2,
        }
        config_out_path.parent.mkdir(parents=True, exist_ok=True)
        config_out_path.write_text(json.dumps(runtime_cfg, indent=2) + "\n", encoding="utf-8")

    icon_small = tv_agent_dir / "icon.png"
    icon_wide = tv_agent_dir / "icon_16b9.png"
    if not icon_small.exists():
        icon_small.write_bytes(make_solid_png(512, 512, (22, 118, 210)))
    if not icon_wide.exists():
        icon_wide.write_bytes(make_solid_png(1920, 1080, (13, 17, 23)))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("config.xml", xml_text.encode("utf-8"))
        zf.write(tv_agent_dir / "index.html", "index.html")
        zf.write(icon_small, "icon.png")
        zf.write(icon_wide, "icon_16b9.png")
        for js_file in sorted(service_dir.glob("*.js")):
            zf.write(js_file, f"service/{js_file.name}")
        if runtime_cfg is not None:
            zf.writestr("service/config.local.json", json.dumps(runtime_cfg, indent=2) + "\n")

    digest = hashlib.sha256(out_path.read_bytes()).hexdigest()
    return {
        "wgt_path": str(out_path),
        "config_path": None if generic else str(config_out_path),
        "sha256": digest,
        "size": out_path.stat().st_size,
        "generic": generic,
        "allowed_ips": normalized_ips,
        "token_preview": None if generic else f"{final_token[:6]}...({len(final_token)} chars)",
        "boot_attrs": boot_attrs,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Package Samsung Tizen Local Agent (.wgt)")
    parser.add_argument(
        "--allow-ip",
        action="append",
        dest="allow_ips",
        help=(
            "IPv4 allowed to access :8765 "
            "(repeatable, e.g. --allow-ip 192.168.1.50; 127.0.0.1 is always included)"
        ),
    )
    parser.add_argument("--port", type=int, default=8765, help="Agent HTTP/WS port (default 8765)")
    parser.add_argument("--error-port", type=int, default=8766, help="Loopback error server port")
    parser.add_argument(
        "--token", default=None, help="Explicit Bearer token (default: reuse or generate 64-hex)"
    )
    parser.add_argument(
        "--boot-attrs",
        action="store_true",
        help="Include auto-restart='true' on-boot='true' on <tizen:service>",
    )
    parser.add_argument(
        "--generic",
        action="store_true",
        help="Build a secret-free generic release .wgt using 60s TV UI Pair Mode",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_DIST_WGT, help="Output .wgt file path")
    args = parser.parse_args(argv)

    allow_ips = args.allow_ips if args.allow_ips else ["127.0.0.1"]
    try:
        result = build_wgt(
            allow_ips=allow_ips,
            port=args.port,
            error_port=args.error_port,
            token=args.token,
            boot_attrs=args.boot_attrs,
            generic=args.generic,
            out_path=args.out,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result, indent=2))
    print("\nInstall on TV (requires apps2samsung-cli v3.3.1+ after enabling TV-Store :26201):")
    print(f'  apps2samsung-cli install "{result["wgt_path"]}" --partner --tv <TV_IP> --yes')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
