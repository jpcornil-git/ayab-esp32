#!/usr/bin/env python3
"""Download and extract AYAB webapp and RA4M1 firmware GitHub release assets.

Reads versions and webapp build type (dev/prod) from a top-level JSON config
file (default: external-artifacts.json):

- Webapp: downloads app-<version>-<type>.zip, extracts it into a temporary
  staging directory (skipping denylisted paths such as index.html,
  dist/main.js, and dist/main.js.map), and replaces <data-dir>/www.
- Firmware: downloads firmware_r4_<x_y_z>.bin and saves it as
  <data-dir>/firmware.bin.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import stat
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from typing import Any, Dict, Optional

PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = PROJECT_ROOT / "external-artifacts.json"
DEFAULT_DIR = PROJECT_ROOT / "external_artifacts"
DEFAULT_DATA_DIR = DEFAULT_DIR / "data"
DEFAULT_STAMP = DEFAULT_DIR / "stamp.json"

WEBAPP_TYPES = ("dev", "prod")
REQUEST_TIMEOUT = 30
USER_AGENT = "ayab-esp32-fetch-releases"


class FetchError(Exception):
    """Raised when configuration is invalid or an asset fetch/extract fails."""

# ----------------------------------
# Utility functions
# ----------------------------------
def _require_non_empty_str(mapping: Dict[str, Any], key: str, section: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise FetchError(f"Config '{section}.{key}' must be a non-empty string.")
    return value.strip()


def load_config(config_path: pathlib.Path) -> Dict[str, Dict[str, str]]:
    if not config_path.is_file():
        raise FetchError(f"Configuration file not found: {config_path}")
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FetchError(f"Failed to read config {config_path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise FetchError(f"Config {config_path} must be a JSON object.")

    webapp_raw = raw.get("webapp")
    firmware_raw = raw.get("firmware")
    if not isinstance(webapp_raw, dict):
        raise FetchError("Config must contain a 'webapp' object.")
    if not isinstance(firmware_raw, dict):
        raise FetchError("Config must contain a 'firmware' object.")

    webapp_type = _require_non_empty_str(webapp_raw, "type", "webapp")
    if webapp_type not in WEBAPP_TYPES:
        allowed = ", ".join(WEBAPP_TYPES)
        raise FetchError(f"Invalid 'webapp.type'={webapp_type!r}; expected one of: {allowed}.")

    return {
        "webapp": {
            "repo": _require_non_empty_str(webapp_raw, "repo", "webapp").strip("/"),
            "version": _require_non_empty_str(webapp_raw, "version", "webapp"),
            "type": webapp_type,
        },
        "firmware": {
            "repo": _require_non_empty_str(firmware_raw, "repo", "firmware").strip("/"),
            "version": _require_non_empty_str(firmware_raw, "version", "firmware"),
        },
    }


def load_stamp(stamp_path: Optional[pathlib.Path]) -> Dict[str, Any]:
    if stamp_path is None or not stamp_path.is_file():
        return {}
    try:
        data = json.loads(stamp_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_stamp(stamp_path: Optional[pathlib.Path], data: Dict[str, Any]) -> None:
    if stamp_path is None:
        return
    stamp_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = stamp_path.with_name(f".{stamp_path.name}.tmp.{os.getpid()}")
    try:
        tmp_path.write_text(json.dumps(data, indent=4) + "\n", encoding="utf-8")
        os.replace(tmp_path, stamp_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def download_to_file(url: str, dest: pathlib.Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp, dest.open("wb") as out:
            shutil.copyfileobj(resp, out)
    except urllib.error.HTTPError as exc:
        raise FetchError(f"HTTP {exc.code} while downloading {url}: {exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise FetchError(f"Failed to download {url}: {exc.reason}") from exc
    except OSError as exc:
        raise FetchError(f"I/O error while downloading {url}: {exc}") from exc

    if dest.stat().st_size == 0:
        raise FetchError(f"Downloaded file is empty: {url}")

# ----------------------------------
# WebApp asset
# ----------------------------------
class WebAppAsset:
    name = "webapp"
    EXCLUDED_PATHS = frozenset(
        {
            ("index.html",),
            ("dist", "main.js"),
            ("dist", "main.js.map"),
        }
    )

    def __init__(self, cfg: Dict[str, str], data_dir: pathlib.Path) -> None:
        self.cfg = cfg
        self.www_dir = data_dir / "www"

    def present(self) -> bool:
        return self.www_dir.is_dir() and any(self.www_dir.iterdir())

    def _extract(self, zip_path: pathlib.Path, staging_dir: pathlib.Path) -> None:
        staging_root = staging_dir.resolve()

        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                for info in zf.infolist():
                    posix = pathlib.PurePosixPath(info.filename)
                    if posix.is_absolute() or ".." in posix.parts or not posix.parts:
                        raise FetchError(f"Unsafe path inside archive: {info.filename}")

                    if any(
                        posix.parts[: len(excluded)] == excluded
                        for excluded in self.EXCLUDED_PATHS
                    ):
                        continue
                    if stat.S_ISLNK(info.external_attr >> 16):
                        raise FetchError(
                            f"Refusing to extract symlink from archive: {info.filename}"
                        )

                    target = (staging_root / pathlib.Path(*posix.parts)).resolve()
                    if not target.is_relative_to(staging_root):
                        raise FetchError(
                            f"Archive entry escapes target directory: {info.filename}"
                        )

                    if info.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(info, "r") as src, target.open("wb") as dst:
                            shutil.copyfileobj(src, dst)
        except zipfile.BadZipFile as exc:
            raise FetchError(
                f"Invalid zip archive downloaded from webapp release: {exc}"
            ) from exc

        if not any(staging_dir.rglob("*")):
            raise FetchError("Webapp archive contains no extractable files after exclusions.")

    def fetch(self) -> None:
        repo = self.cfg["repo"]
        version = self.cfg["version"]
        flavor = self.cfg["type"]
        asset_name = f"app-{version}-{flavor}.zip"
        url = f"https://github.com/{repo}/releases/download/{version}/{asset_name}"

        print(f"Downloading webapp {version} ({flavor}) from {url}")
        with tempfile.TemporaryDirectory(prefix="ayab_webapp_") as tmp:
            tmp_path = pathlib.Path(tmp)
            zip_path = tmp_path / asset_name
            staging_dir = tmp_path / "extracted"
            staging_dir.mkdir()

            download_to_file(url, zip_path)
            self._extract(zip_path, staging_dir)
            if self.www_dir.exists():
                shutil.rmtree(self.www_dir)
            self.www_dir.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(staging_dir, self.www_dir)

        print(f"Updated {self.www_dir}")


# ----------------------------------
# Firmware asset
# ----------------------------------
class FirmwareAsset:
    name = "firmware"

    def __init__(self, cfg: Dict[str, str], data_dir: pathlib.Path) -> None:
        self.cfg = cfg
        self.data_dir = data_dir
        self.dest = data_dir / "firmware.bin"

    def present(self) -> bool:
        return self.dest.is_file() and self.dest.stat().st_size > 0

    @staticmethod
    def _asset_name(version: str) -> str:
        normalized = version[1:] if version.startswith("v") else version
        normalized = normalized.replace(".", "_")
        return f"firmware_r4_{normalized}.bin"

    def fetch(self) -> None:
        repo = self.cfg["repo"]
        version = self.cfg["version"]
        asset_name = self._asset_name(version)
        url = f"https://github.com/{repo}/releases/download/{version}/{asset_name}"

        print(f"Downloading firmware {version} from {url}")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = self.data_dir / f".firmware.bin.tmp.{os.getpid()}"
        try:
            download_to_file(url, tmp_path)
            os.replace(tmp_path, self.dest)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

        print(f"Updated {self.dest} ({self.dest.stat().st_size} bytes)")

# ----------------------------------
# Main entry point and argument parsing
# ----------------------------------
def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch AYAB webapp and RA4M1 firmware release assets."
    )
    parser.add_argument(
        "--config",
        type=pathlib.Path,
        default=DEFAULT_CONFIG,
        help=f"Path to release configuration JSON (default: {DEFAULT_CONFIG})",
    )
    parser.add_argument(
        "--data-dir",
        type=pathlib.Path,
        default=DEFAULT_DATA_DIR,
        help=f"Path to LittleFS data directory (default: {DEFAULT_DATA_DIR})",
    )
    parser.add_argument(
        "--stamp",
        type=pathlib.Path,
        default=DEFAULT_STAMP,
        help=f"Stamp file used to skip re-downloading unchanged releases (default: {DEFAULT_STAMP})",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force re-downloading assets even if stamp matches.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    try:
        config = load_config(args.config)
        stamp = load_stamp(args.stamp)
        assets = [
            WebAppAsset(config["webapp"], args.data_dir),
            FirmwareAsset(config["firmware"], args.data_dir),
        ]

        updated = False
        for asset in assets:
            if args.force or stamp.get(asset.name) != asset.cfg or not asset.present():
                asset.fetch()
                stamp[asset.name] = asset.cfg
                updated = True

        if not updated:
            print(
                f"Release assets up to date "
                f"(webapp {config['webapp']['version']} {config['webapp']['type']}, "
                f"firmware {config['firmware']['version']})."
            )
            return 0

        save_stamp(args.stamp, stamp)
        return 0
    except FetchError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
