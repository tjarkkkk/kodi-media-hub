#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build script for the Media Hub Kodi GitHub-Pages repository (/docs).

Generates:
- docs/<addon_id>/<addon_id>-<version>.zip  (Kodi datadir layout)
- docs/repository.media.hub-<version>.zip   (One-click root ZIP for Kodi File Manager)
- docs/addons.xml & docs/addons.xml.md5
- docs/index.html (+ subdirectory index.html files) in Apache/Nginx directory-listing format
- docs/.nojekyll

Usage:
    python3 build_repo.py
    python3 build_repo.py --repo-url https://<user>.github.io/<repo>/
"""

import argparse
import datetime
import hashlib
import html
import os
import shutil
import xml.etree.ElementTree as ET
import zipfile
from typing import Dict, List, Tuple

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
DOCS_DIR = os.path.join(ROOT_DIR, "docs")
ADDON_DIRS = ["script.media.hub", "repository.media.hub"]

EXCLUDED_DIRS = {"__pycache__", ".git", ".pytest_cache", ".mypy_cache", ".vscode", ".idea"}
EXCLUDED_EXTS = {".pyc", ".pyo", ".tmp", ".log"}
EXCLUDED_FILES = {".DS_Store", "Thumbs.db"}


def update_repo_url(repo_url: str) -> None:
    """Optionally stamp the user's GitHub Pages URL into repository.media.hub/addon.xml."""
    base = repo_url.strip()
    if not base.endswith("/"):
        base += "/"

    repo_xml_path = os.path.join(ROOT_DIR, "repository.media.hub", "addon.xml")
    tree = ET.parse(repo_xml_path)
    root = tree.getroot()
    for ext in root.findall("extension"):
        if ext.get("point") == "xbmc.addon.repository":
            for dir_elem in ext.findall("dir"):
                info = dir_elem.find("info")
                checksum = dir_elem.find("checksum")
                datadir = dir_elem.find("datadir")
                if info is not None:
                    info.text = base + "addons.xml"
                if checksum is not None:
                    checksum.text = base + "addons.xml.md5"
                if datadir is not None:
                    datadir.text = base

    ET.indent(tree, space="    ") if hasattr(ET, "indent") else None
    xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    with open(repo_xml_path, "wb") as fh:
        fh.write(xml_bytes + b"\n")
    print("Updated repository.media.hub/addon.xml with base URL: {}".format(base))


def parse_addon_metadata(addon_dir: str) -> Tuple[str, str, str]:
    """Return (addon_id, version, raw_xml_body_without_declaration)."""
    xml_path = os.path.join(addon_dir, "addon.xml")
    if not os.path.isfile(xml_path):
        raise FileNotFoundError("Missing addon.xml in {}".format(addon_dir))

    tree = ET.parse(xml_path)
    root = tree.getroot()
    addon_id = root.get("id")
    version = root.get("version")
    if not addon_id or not version:
        raise ValueError("Invalid addon.xml in {}: missing id or version".format(addon_dir))

    with open(xml_path, "r", encoding="utf-8") as fh:
        lines = fh.readlines()

    # Strip XML declaration line so it embeds cleanly inside <addons>...</addons>
    body_lines = [ln for ln in lines if not ln.lstrip().startswith("<?xml")]
    return addon_id, version, "".join(body_lines).strip()


def should_skip_file(filename: str) -> bool:
    if filename in EXCLUDED_FILES:
        return True
    _, ext = os.path.splitext(filename)
    return ext.lower() in EXCLUDED_EXTS


def create_addon_zip(addon_src_dir: str, addon_id: str, version: str, dest_zip_path: str) -> None:
    """Create a clean Kodi-compliant add-on ZIP with <addon_id>/ top-level folder."""
    os.makedirs(os.path.dirname(dest_zip_path), exist_ok=True)
    with zipfile.ZipFile(dest_zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for dirpath, dirnames, filenames in os.walk(addon_src_dir):
            dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_DIRS)
            for fname in sorted(filenames):
                if should_skip_file(fname):
                    continue
                abs_path = os.path.join(dirpath, fname)
                rel_path = os.path.relpath(abs_path, addon_src_dir)
                arc_name = os.path.join(addon_id, rel_path).replace(os.sep, "/")
                zf.write(abs_path, arc_name)


def copy_addon_assets(addon_src_dir: str, target_dir: str) -> None:
    """Copy icon.png and fanart.png next to the ZIP for Kodi repo artwork previews."""
    res_dir = os.path.join(addon_src_dir, "resources")
    for fname in ("icon.png", "fanart.png", "fanart.jpg"):
        src = os.path.join(res_dir, fname)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(target_dir, fname))


def format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return "{}B".format(num_bytes)
    if num_bytes < 1024 * 1024:
        return "{:.1f}K".format(num_bytes / 1024.0)
    return "{:.1f}M".format(num_bytes / (1024.0 * 1024.0))


def write_directory_index(directory: str, title: str, include_parent: bool = False) -> None:
    """Generate an Apache/Nginx-compatible directory listing index.html for Kodi File Manager."""
    entries: List[Tuple[str, bool, int, str]] = []
    for name in sorted(os.listdir(directory)):
        if name in ("index.html", ".nojekyll"):
            continue
        full = os.path.join(directory, name)
        is_dir = os.path.isdir(full)
        mtime = datetime.datetime.fromtimestamp(os.path.getmtime(full)).strftime("%d-%b-%Y %H:%M")
        size = 0 if is_dir else os.path.getsize(full)
        entries.append((name, is_dir, size, mtime))

    # Put directories first, then ZIP files, then other files
    entries.sort(key=lambda e: (not e[1], not e[0].endswith(".zip"), e[0].lower()))

    lines = [
        "<!DOCTYPE html>",
        "<html>",
        "<head>",
        '    <meta charset="utf-8">',
        "    <title>Index of {}</title>".format(html.escape(title)),
        "</head>",
        "<body>",
        "<h1>Index of {}</h1>".format(html.escape(title)),
        "<hr><pre>",
    ]
    if include_parent:
        lines.append('<a href="../">../</a>')

    for name, is_dir, size, mtime in entries:
        href = name + "/" if is_dir else name
        display = href
        size_str = "-" if is_dir else format_size(size)
        pad = " " * max(1, 48 - len(display))
        lines.append(
            '<a href="{href}">{label}</a>{pad}{mtime:>17}  {size:>8}'.format(
                href=html.escape(href),
                label=html.escape(display),
                pad=pad,
                mtime=mtime,
                size=size_str,
            )
        )

    lines.extend(["</pre><hr>", "</body>", "</html>", ""])
    with open(os.path.join(directory, "index.html"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))


def build_repository() -> Dict[str, str]:
    """Build complete /docs GitHub Pages Kodi repository."""
    if os.path.exists(DOCS_DIR):
        shutil.rmtree(DOCS_DIR)
    os.makedirs(DOCS_DIR, exist_ok=True)

    # Disable Jekyll on GitHub Pages
    with open(os.path.join(DOCS_DIR, ".nojekyll"), "w", encoding="utf-8") as fh:
        fh.write("")

    addon_xml_fragments: List[str] = []
    built_zips: Dict[str, str] = {}

    for folder_name in ADDON_DIRS:
        addon_src = os.path.join(ROOT_DIR, folder_name)
        addon_id, version, xml_body = parse_addon_metadata(addon_src)
        addon_xml_fragments.append(xml_body)

        zip_filename = "{}-{}.zip".format(addon_id, version)
        addon_docs_dir = os.path.join(DOCS_DIR, addon_id)
        os.makedirs(addon_docs_dir, exist_ok=True)
        zip_dest = os.path.join(addon_docs_dir, zip_filename)

        create_addon_zip(addon_src, addon_id, version, zip_dest)
        copy_addon_assets(addon_src, addon_docs_dir)
        write_directory_index(addon_docs_dir, "/{}/".format(addon_id), include_parent=True)
        built_zips[addon_id] = zip_dest

        # Place repository ZIP directly in /docs root as well for 1-click Kodi File Manager install
        if addon_id == "repository.media.hub":
            root_zip = os.path.join(DOCS_DIR, zip_filename)
            shutil.copy2(zip_dest, root_zip)

        print("Packed {} -> {}".format(addon_id, os.path.relpath(zip_dest, ROOT_DIR)))

    # Generate docs/addons.xml
    addons_xml_content = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        "<addons>\n"
        + "\n".join(addon_xml_fragments)
        + "\n</addons>\n"
    )
    # Validate generated addons.xml before writing
    ET.fromstring(addons_xml_content.encode("utf-8"))

    addons_xml_path = os.path.join(DOCS_DIR, "addons.xml")
    with open(addons_xml_path, "wb") as fh:
        fh.write(addons_xml_content.encode("utf-8"))

    # Generate docs/addons.xml.md5
    md5_digest = hashlib.md5(addons_xml_content.encode("utf-8")).hexdigest()
    md5_path = os.path.join(DOCS_DIR, "addons.xml.md5")
    with open(md5_path, "w", encoding="utf-8") as fh:
        fh.write(md5_digest)

    # Generate root docs/index.html for Kodi File Manager
    write_directory_index(DOCS_DIR, "/", include_parent=False)

    print("Generated docs/addons.xml (MD5: {})".format(md5_digest))
    print("Generated docs/index.html for Kodi File Manager")
    return built_zips


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Media Hub Kodi repository into /docs for GitHub Pages.")
    parser.add_argument(
        "--repo-url",
        default="",
        help="GitHub Pages base URL (e.g. https://<user>.github.io/<repo>/) to write into repository.media.hub/addon.xml",
    )
    args = parser.parse_args()

    if args.repo_url:
        update_repo_url(args.repo_url)

    build_repository()


if __name__ == "__main__":
    main()
