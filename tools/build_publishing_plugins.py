#!/usr/bin/env python3
"""Build Sunaba Studio publishing template plugin packages (.spkg).

Each platform folder in <publishingPlugins>/ becomes its own Studio plugin package:

    packages/gg.sunaba.studio.publish.<platform>-<version>.spkg
      package.json    manifest read by the Sunaba package manager ("type": "plugin")
      plugin.slib     the compiled Studio plugin and its embedded player zip archive(s)

and index.json at the repository root is updated with their entries and sha256 checksums,
preserving all other packages (such as base textures) listed in index.json.

Builds are reproducible: zip entries are sorted, stored uncompressed (player archives are
already compressed), and timestamped 1980-01-01.

Usage:
    python tools/build_publishing_plugins.py [--plugins PATH] [--out PATH]
                                             [--package-base-url URL] [--haxe CMD]
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

ID_PREFIX = "gg.sunaba.studio.publish."
DEFAULT_PACKAGE_BASE_URL = "https://media.githubusercontent.com/media/sunabagg/main/main/"
AUTHOR = "Sunaba"
SPKG_FORMAT = 1
FIXED_TIME = (1980, 1, 1, 0, 0, 0)
COPY_CHUNK = 1024 * 1024

PLUGINS = [
    {
        "folder": "windows",
        "sproj": "WindowsPublish.sproj",
        "id": "gg.sunaba.studio.publish.windows",
        "name": "Windows Publish Template",
        "description": "Windows publish template for Sunaba Studio (x86_64, x86, arm64).",
    },
    {
        "folder": "macos",
        "sproj": "MacPublish.sproj",
        "id": "gg.sunaba.studio.publish.macos",
        "name": "macOS Publish Template",
        "description": "macOS publish template for Sunaba Studio (universal, arm64, x86_64).",
    },
    {
        "folder": "linux",
        "sproj": "LinuxPublish.sproj",
        "id": "gg.sunaba.studio.publish.linux",
        "name": "Linux Publish Template",
        "description": "Linux publish template for Sunaba Studio (x86_64, arm64).",
    },
    {
        "folder": "web",
        "sproj": "WebPublish.sproj",
        "id": "gg.sunaba.studio.publish.web",
        "name": "Web Publish Template",
        "description": "Web publish template for Sunaba Studio.",
    },
]


def make_zip_info(name):
    info = zipfile.ZipInfo(name, date_time=FIXED_TIME)
    info.compress_type = zipfile.ZIP_STORED
    info.external_attr = 0o644 << 16
    return info


def zip_write_bytes(zf, name, data):
    zf.writestr(make_zip_info(name), data)


def zip_write_file(zf, name, src_path):
    info = make_zip_info(name)
    info.file_size = os.path.getsize(src_path)
    with open(src_path, "rb") as src, zf.open(info, "w") as dst:
        shutil.copyfileobj(src, dst, COPY_CHUNK)


def list_files(folder):
    if not os.path.isdir(folder):
        return []
    result = []
    for root, _dirs, files in os.walk(folder):
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), folder).replace(os.sep, "/")
            result.append(rel)
    return sorted(result)


def filesystem_json(paths):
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


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(COPY_CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def compile_haxe_plugin(plugin_dir, sproj, haxe_cmd, out_lua_path):
    script_dir = sproj.get("scriptdir", "src")
    entrypoint = sproj["pluginEntrypoint"]
    cmd = [
        haxe_cmd,
        "--class-path", script_dir,
        "-main", entrypoint,
        "--library", "libsunaba",
        "--library", "sunaba-studio",
        "--library", "gamepak",
        "-lua", out_lua_path,
        "-D", "lua-vanilla",
        "-dce", "std",
    ]
    for lib in sproj.get("libraries", []):
        cmd.extend(["--library", lib])
    for flag in sproj.get("compilerFlags", []):
        if flag in ("-D absolute-path", "-D source-map", "-dce std"):
            continue
        cmd.extend(flag.split())

    subprocess.run(cmd, cwd=plugin_dir, check=True)


def build_plugin_slib(plugin_dir, sproj, haxe_cmd, slib_out_path):
    luabin = sproj.get("luabin", "main.lua")
    assets_dir = os.path.join(plugin_dir, sproj.get("assetsdir", "assets"))
    asset_paths = list_files(assets_dir)
    if not asset_paths:
        raise RuntimeError("No player archive assets found in %s" % assets_dir)

    with tempfile.TemporaryDirectory(prefix="sunaba-plugin-") as tmpdir:
        compiled_lua = os.path.join(tmpdir, luabin)
        compile_haxe_plugin(plugin_dir, sproj, haxe_cmd, compiled_lua)

        header = {
            "name": sproj["name"],
            "version": str(sproj["version"]),
            "rootUrl": sproj["rootUrl"],
            "luabin": luabin,
            "runtime": "haxe",
            "type": "plugin",
        }

        vfs_paths = [luabin] + asset_paths
        with zipfile.ZipFile(slib_out_path, "w", allowZip64=True) as zf:
            zip_write_file(zf, luabin, compiled_lua)
            for rel in asset_paths:
                zip_write_file(zf, rel, os.path.join(assets_dir, rel))
            zip_write_bytes(zf, "header.json", json.dumps(header, separators=(",", ":")).encode("utf-8"))
            zip_write_bytes(zf, "filesystem.json", filesystem_json(vfs_paths).encode("utf-8"))

    return len(asset_paths)


def build_spkg_file(manifest, slib_path, spkg_out_path):
    manifest_bytes = (json.dumps(manifest, indent=4) + "\n").encode("utf-8")
    with zipfile.ZipFile(spkg_out_path, "w", allowZip64=True) as zf:
        zip_write_bytes(zf, "package.json", manifest_bytes)
        zip_write_file(zf, manifest["payload"], slib_path)


def main():
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--plugins", default=os.path.join(os.path.dirname(repo_root), "publishingPlugins"),
                        help="path to the publishingPlugins directory")
    parser.add_argument("--out", default=repo_root,
                        help="output package repository root")
    parser.add_argument("--package-base-url", default=DEFAULT_PACKAGE_BASE_URL,
                        help='prefix for package URLs in index.json; "" for relative paths')
    parser.add_argument("--haxe", default="haxe",
                        help="Haxe compiler executable (default: haxe)")
    args = parser.parse_args()

    base_url = args.package_base_url
    if base_url and not base_url.endswith("/"):
        base_url += "/"

    packages_dir = os.path.join(args.out, "packages")
    os.makedirs(packages_dir, exist_ok=True)

    entries = []
    written = set()

    for spec in PLUGINS:
        plugin_dir = os.path.join(args.plugins, spec["folder"])
        sproj_path = os.path.join(plugin_dir, spec["sproj"])
        if not os.path.isfile(sproj_path):
            raise FileNotFoundError("Missing plugin project file: %s" % sproj_path)

        with open(sproj_path, encoding="utf-8") as fh:
            sproj = json.load(fh)

        version = str(sproj["version"])
        package_id = spec["id"]
        manifest = {
            "format": SPKG_FORMAT,
            "id": package_id,
            "name": spec["name"],
            "type": "plugin",
            "version": version,
            "description": spec["description"],
            "author": AUTHOR,
            "dependencies": [],
            "payload": "plugin.slib",
        }

        file_name = "%s-%s.spkg" % (package_id, version)
        spkg_path = os.path.join(packages_dir, file_name)

        with tempfile.TemporaryDirectory(prefix="sunaba-spkg-") as tmpdir:
            slib_path = os.path.join(tmpdir, "plugin.slib")
            asset_count = build_plugin_slib(plugin_dir, sproj, args.haxe, slib_path)
            build_spkg_file(manifest, slib_path, spkg_path)

        written.add(file_name)
        digest = sha256_file(spkg_path)
        size_mb = os.path.getsize(spkg_path) / 1e6

        entry = {k: manifest[k] for k in ("id", "name", "type", "version", "description", "author", "dependencies")}
        entry["url"] = base_url + "packages/" + file_name
        entry["sha256"] = digest
        entries.append(entry)
        print("built %s (%d player archive%s, %.1f MB)" % (
            file_name, asset_count, "" if asset_count == 1 else "s", size_mb
        ))

    for name in os.listdir(packages_dir):
        if name.startswith(ID_PREFIX) and name.endswith(".spkg") and name not in written:
            os.remove(os.path.join(packages_dir, name))
            print("removed stale %s" % name)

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
    print("wrote index.json: %d publishing plugin packages, %d other" % (len(entries), len(others)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
