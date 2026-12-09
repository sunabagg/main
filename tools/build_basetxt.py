#!/usr/bin/env python3
"""Build Sunaba packages (.spkg) for the base texture libraries.

Every folder in <basetxt>/assets/ becomes its own library package:

    packages/gg.sunaba.basetxt.<name>-<version>.spkg
      package.json    manifest read by the Sunaba package manager
      library.slib    the texture library, in the same format Sunaba has always
                      shipped it (header.json, filesystem.json, textures/...)

and index.json at the repository root lists them all, with sha256 checksums.

Builds are reproducible: entries are sorted and timestamped 1980-01-01, so
rebuilding unchanged textures produces byte-identical packages.

Usage:
    python tools/build_basetxt.py [--basetxt PATH] [--out PATH] [--package-base-url URL]

Defaults: --basetxt ../basetxt (next to this repository), --out the repository root,
--package-base-url the GitHub LFS media URL of this repository (see below).

Package URLs in index.json are --package-base-url + "packages/<file>". The packages are
stored with Git LFS, which GitHub only serves from media.githubusercontent.com, while
index.json (not in LFS) is only served from raw.githubusercontent.com. So the index is
fetched from raw and lists absolute media URLs for the packages. Pass
--package-base-url "" for paths relative to index.json, e.g. for a local copy or a
server that serves both.
"""

import argparse
import hashlib
import io
import json
import os
import sys
import zipfile

ID_PREFIX = "gg.sunaba.basetxt."
DEFAULT_PACKAGE_BASE_URL = "https://media.githubusercontent.com/media/sunabagg/main/main/"
AUTHOR = "Sunaba"
SPKG_FORMAT = 1
FIXED_TIME = (1980, 1, 1, 0, 0, 0)


def zip_entry(zf, name, data):
    info = zipfile.ZipInfo(name, date_time=FIXED_TIME)
    info.compress_type = zipfile.ZIP_STORED  # PNG/JPG are already compressed
    info.external_attr = 0o644 << 16
    zf.writestr(info, data)


def list_files(folder):
    """All files under folder as sorted paths relative to it, using '/'."""
    result = []
    for root, _dirs, files in os.walk(folder):
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), folder).replace(os.sep, "/")
            result.append(rel)
    return sorted(result)


def filesystem_json(paths):
    """The filesystem.json tree Sunaba writes into every .slib."""
    root = {"folders": [], "files": []}
    folders = {"": root}

    def folder_for(path):
        if path in folders:
            return folders[path]
        parent_path, _, name = path.rpartition("/")
        parent = folder_for(parent_path)
        node = {"name": name, "path": path, "folders": [], "files": []}
        parent["folders"].append(node)
        folders[path] = node
        return node

    for p in paths:
        parent_path, _, name = p.rpartition("/")
        folder_for(parent_path)["files"].append({"name": name, "path": p})
    root["files"].append({"name": "header.json", "path": "header.json"})
    return json.dumps(root, separators=(",", ":"))


def build_slib(asset_dir, lib_name, version):
    paths = list_files(asset_dir)
    header = {
        "name": lib_name,
        "version": version,
        "rootUrl": lib_name + "://",
        "luabin": "main.lua",
        "runtime": "none",
        "type": "library",
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for p in paths:
            with open(os.path.join(asset_dir, p), "rb") as fh:
                zip_entry(zf, p, fh.read())
        zip_entry(zf, "header.json", json.dumps(header, separators=(",", ":")))
        zip_entry(zf, "filesystem.json", filesystem_json(paths))
    return buf.getvalue(), len(paths)


def build_spkg(manifest, slib_bytes):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zip_entry(zf, "package.json", json.dumps(manifest, indent=4) + "\n")
        zip_entry(zf, manifest["payload"], slib_bytes)
    return buf.getvalue()


def main():
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--basetxt", default=os.path.join(os.path.dirname(repo_root), "basetxt"))
    parser.add_argument("--out", default=repo_root)
    parser.add_argument("--package-base-url", default=DEFAULT_PACKAGE_BASE_URL,
                        help='prefix for package URLs in index.json; "" for relative paths')
    args = parser.parse_args()

    sproj_path = os.path.join(args.basetxt, "BaseTextures.sproj")
    with open(sproj_path, encoding="utf-8") as fh:
        version = str(json.load(fh)["version"])

    base_url = args.package_base_url
    if base_url and not base_url.endswith("/"):
        base_url += "/"

    assets = os.path.join(args.basetxt, "assets")
    packages_dir = os.path.join(args.out, "packages")
    os.makedirs(packages_dir, exist_ok=True)

    entries = []
    written = set()
    for folder in sorted(os.listdir(assets), key=str.lower):
        asset_dir = os.path.join(assets, folder)
        if not os.path.isdir(asset_dir):
            continue
        # Same naming as the .slib files Sunaba ships: "Simple Sky" -> "simple_sky".
        lib_name = folder.lower().replace(" ", "_")
        package_id = ID_PREFIX + lib_name
        display_name = folder.replace("_", " ")

        slib, count = build_slib(asset_dir, lib_name, version)
        manifest = {
            "format": SPKG_FORMAT,
            "id": package_id,
            "name": display_name,
            "type": "library",
            "version": version,
            "description": "%s base textures (%d %s)." % (display_name, count, "texture" if count == 1 else "textures"),
            "author": AUTHOR,
            "dependencies": [],
            "payload": "library.slib",
        }
        spkg = build_spkg(manifest, slib)
        file_name = "%s-%s.spkg" % (package_id, version)
        path = os.path.join(packages_dir, file_name)
        with open(path, "wb") as fh:
            fh.write(spkg)
        written.add(file_name)

        entry = {k: manifest[k] for k in ("id", "name", "type", "version", "description", "author", "dependencies")}
        entry["url"] = base_url + "packages/" + file_name
        entry["sha256"] = hashlib.sha256(spkg).hexdigest()
        entries.append(entry)
        print("built %s (%d textures, %.1f MB)" % (file_name, count, len(spkg) / 1e6))

    # Drop base texture packages left over from earlier builds (renamed folders,
    # old versions). Other packages in this repository are left alone.
    for name in os.listdir(packages_dir):
        if name.startswith(ID_PREFIX) and name.endswith(".spkg") and name not in written:
            os.remove(os.path.join(packages_dir, name))
            print("removed stale %s" % name)

    # Replace this script's entries in index.json, keeping any other packages listed there.
    index_path = os.path.join(args.out, "index.json")
    index = {"name": "Sunaba", "packages": []}
    if os.path.exists(index_path):
        with open(index_path, encoding="utf-8") as fh:
            index = json.load(fh)
    others = [p for p in index.get("packages", []) if not str(p.get("id", "")).startswith(ID_PREFIX)]
    index["packages"] = sorted(others + entries, key=lambda p: p["id"])
    with open(index_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(index, fh, indent=4)
        fh.write("\n")
    print("wrote index.json: %d base texture packages, %d other" % (len(entries), len(others)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
