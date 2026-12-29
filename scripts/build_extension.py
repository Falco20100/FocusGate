"""Build the FocusGate Bridge extension packages.

- Chromium (Chrome/Edge): load the browser-extension folder as unpacked, as is.
- Firefox: needs background.scripts instead of background.service_worker and an
  add-on id. This script writes dist/extensions/browser-extension-firefox/ and
  dist/extensions/FocusGate-Bridge-<version>-firefox.xpi.

Usage: python scripts/build_extension.py
"""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "browser-extension"
OUT = ROOT / "dist" / "extensions"
FIREFOX_DIR = OUT / "browser-extension-firefox"


def firefox_manifest(manifest: dict) -> dict:
    out = json.loads(json.dumps(manifest))
    out["background"] = {"scripts": ["background.js"]}
    out["browser_specific_settings"] = {
        "gecko": {"id": "focusgate-bridge@focusgate.local", "strict_min_version": "109.0"}
    }
    return out


def main() -> int:
    manifest = json.loads((SRC / "manifest.json").read_text(encoding="utf-8"))
    version = manifest.get("version", "0.0.0")
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True, exist_ok=True)

    # Chrome/Edge: copy the folder as it is, plus a zip for easy download.
    chromium_dir = OUT / "browser-extension-chromium"
    shutil.copytree(SRC, chromium_dir)
    chromium_zip = OUT / f"FocusGate-Bridge-{version}-chromium.zip"
    with zipfile.ZipFile(chromium_zip, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(SRC.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(SRC).as_posix())

    # Firefox: copy with the Firefox manifest (event page script, not service worker).
    for path in sorted(SRC.rglob("*")):
        if not path.is_file():
            continue
        target = FIREFOX_DIR / path.relative_to(SRC)
        target.parent.mkdir(parents=True, exist_ok=True)
        if path.name == "manifest.json":
            target.write_text(json.dumps(firefox_manifest(manifest), indent=2) + "\n", encoding="utf-8")
        else:
            shutil.copy2(path, target)

    xpi = OUT / f"FocusGate-Bridge-{version}-firefox.xpi"
    with zipfile.ZipFile(xpi, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(FIREFOX_DIR.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(FIREFOX_DIR).as_posix())
    # Same content as the .xpi, with a .zip name. Firefox blocks a direct click on
    # an unsigned .xpi ("prevented this site from installing an unverified add-on")
    # but downloads a .zip without a prompt; unzip it, then load manifest.json.
    firefox_zip = OUT / f"FocusGate-Bridge-{version}-firefox.zip"
    shutil.copyfile(xpi, firefox_zip)
    print(f"Firefox package: {xpi}")
    print(f"Firefox zip (for download): {firefox_zip}")
    print(f"Firefox unpacked folder: {FIREFOX_DIR}")
    print(f"Chromium folder: {chromium_dir}")
    print(f"Chromium zip: {chromium_zip}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
