# Sunaba package repository

A repository for the Sunaba package manager (the **Packages** tab in Sunaba Desktop).

```
index.json                        the repository index: every package, its version and sha256
packages/*.spkg                   the packages
tools/build_basetxt.py            builds the base texture packages from the basetxt project
tools/build_publishing_plugins.py builds the Studio publishing template plugin packages
```

## Using it

In Sunaba Desktop, open **Packages**, paste this into **Repository index URL**, and click
**Add Repository**:

```
https://raw.githubusercontent.com/sunabagg/main/main/index.json
```

The `.spkg` files are stored with Git LFS, and GitHub splits them across two hosts:
`raw.githubusercontent.com` serves `index.json` but only LFS pointer files for the
packages, while `media.githubusercontent.com` serves the packages but not `index.json`.
So the index is read from raw and lists each package by its absolute media URL.

To use a local copy instead, rebuild with `--package-base-url ""` so package URLs are
relative to `index.json`, then add the path of `index.json` as the repository.

## Base textures

Each texture set in [basetxt](https://github.com/sunabagg/basetxt) (`assets/<Name>/`) is its
own library package, `gg.sunaba.basetxt.<name>`. The library inside each package is the same
`.slib` Sunaba used to bundle, with the same `rootUrl` (for example `brick://`), so existing
references to those textures keep working once the package is installed. `blockout` and
`special` are still bundled with Sunaba as well.

To rebuild after changing basetxt (expects it checked out next to this repository):

```
python tools/build_basetxt.py
```

or point it elsewhere with `--basetxt PATH`. Package URLs default to this repository's
media URL (`--package-base-url`). Builds are reproducible, so only changed texture
sets produce new package files. Packages from removed texture sets are deleted, and other
packages listed in `index.json` are kept.

## Studio publishing templates

Standalone platform publish templates for Sunaba Studio (`windows`, `macos`, `linux`, `web`),
each packaged as a Studio plugin (`"type": "plugin"`) bundling its publish template and player
archive(s):

- `gg.sunaba.studio.publish.windows` — Windows (`x86_64`, `x86`, `arm64`)
- `gg.sunaba.studio.publish.macos` — macOS (`universal`, `arm64`, `x86_64`)
- `gg.sunaba.studio.publish.linux` — Linux (`x86_64`, `arm64`)
- `gg.sunaba.studio.publish.web` — Web

To rebuild from `publishingPlugins` (checked out next to this repository):

```
python tools/build_publishing_plugins.py
```

or point it elsewhere with `--plugins PATH`.

## Studio plugins

- `gg.sunaba.studio.ambientcg` — AmbientCG: browse [ambientCG](https://ambientcg.com) and import its
  materials from Studio's **Tools** menu. Built with Studio from the `sunaba-ambientcg` project.

## Package format

A `.spkg` is a zip archive with a `package.json` manifest and the app or library it names:

```json
{
    "format": 1,
    "id": "gg.sunaba.basetxt.brick",
    "name": "Brick",
    "type": "library",
    "version": "0.7",
    "description": "Brick base textures (20 textures).",
    "author": "Sunaba",
    "dependencies": [],
    "payload": "library.slib"
}
```

`type` is `app` (payload `.snb`), `library` or `plugin` (payload `.slib`). Sunaba Studio's
"Sunaba package (.spkg)" publish template builds packages from a project.
