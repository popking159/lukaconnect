# LukaConnect

**LukaConnect** is a modern, universal pure-Python streaming plugin for **Enigma2** receivers, featuring TMDb & IMDb discovery, fast multi-server stream resolution, preferred audio language selection, frosted-glass backdrop UI, Modern & Classic players, advanced subtitle customization, download manager, and an All EPG List grabber.

[![Latest Release](https://img.shields.io/github/v/release/popking159/lukaconnect?label=Latest%20Release)](https://github.com/popking159/lukaconnect/releases/latest)
[![Release Workflow](https://github.com/popking159/lukaconnect/actions/workflows/release.yml/badge.svg)](https://github.com/popking159/lukaconnect/actions/workflows/release.yml)

---

## Features

- **Universal Pure-Python Package (`Architecture: all`)**: Zero `.so` binaries or cross-compilers needed — one IPK works on every Enigma2 box.
- **Python 3.15 Ready**: Validated via GitHub Actions across Python **3.12, 3.13, 3.14, and 3.15** (and compatible with Python 3.8+).
- **Fast Multi-Server Stream Resolution**: Parallel `vidsrc` + `nova` auto-resolution with local HLS proxy, DoH failover, and `/plp/` segment header stripping.
- **Server, Hosting Site & Audio Selection**: Choose preferred streaming server, hosting site, and audio language directly from Settings.
- **Modern & Classic Players**: Kanasa-inspired Modern Player infobar with quick seek, progress navigation, quality selector, audio selector, SubsSupportPro integration, and instant subtitle style menu.
- **Subtitle Support**: Arabic, English, German, French, Italian, Spanish, Turkish, Albanian, Serbian, Croatian, Greek, Romanian, Bulgarian, and Portuguese — with font, size, color, position, background opacity, and outline customization (up to 8px / 10 outline colors).
- **Frosted-Glass UI & High-Contrast Highlights**: Glassy transparent metadata cards over TMDb backdrops, clearlogo overlay, and high-contrast selection gradients matching your selected theme.
- **All EPG List**: Full scrollable EPG schedule viewer integrated into the plugin.
- **Download Manager & Favourites**: Background downloads and persistent favourites list.
- **Automatic Online Updater**: Checks `update.json` and installs updates directly from the **latest GitHub Release**.

---

## Compatibility

| Requirement | Supported |
| :--- | :--- |
| **Package Architecture** | `all` (Universal pure Python) |
| **Receiver Architectures** | `aarch64`, `armv7ahf-neon`, `cortexa15hf-neon-vfpv4`, `mips32el`, etc. |
| **Python Versions** | Python **3.8 – 3.15+** (CI-validated on **3.12, 3.13, 3.14, 3.15**) |
| **Package Managers** | `opkg` (OpenATV, OpenPLi, OpenViX, OpenBH, Egami, etc.) & `apt`/`dpkg` |

---

## Installation

### One-Liner Installer (Recommended — Always Fetches Latest Release)

Run via Telnet or SSH on your Enigma2 receiver:

```sh
wget -qO - https://raw.githubusercontent.com/popking159/lukaconnect/main/myinstaller.sh | /bin/sh
```

`myinstaller.sh` automatically resolves the latest release from GitHub Releases, verifies the IPK archive integrity, cleanly removes any legacy compiled `.so` installation, installs the new universal package, and prompts you to restart Enigma2.

### Direct Download (Latest Release)

- **Permanent Latest Release IPK:**
  [`enigma2-plugin-extensions-lukaconnect_all.ipk`](https://github.com/popking159/lukaconnect/releases/latest/download/enigma2-plugin-extensions-lukaconnect_all.ipk)
- **All Releases & Changelogs:**
  [GitHub Releases](https://github.com/popking159/lukaconnect/releases)

### Manual Installation

```sh
wget -O /tmp/enigma2-plugin-extensions-lukaconnect_all.ipk \
  https://github.com/popking159/lukaconnect/releases/latest/download/enigma2-plugin-extensions-lukaconnect_all.ipk
opkg install --force-reinstall --force-overwrite /tmp/enigma2-plugin-extensions-lukaconnect_all.ipk
rm -f /tmp/enigma2-plugin-extensions-lukaconnect_all.ipk
```

Restart Enigma2 (GUI) after installing.

---

## Repository Structure

```text
.
├── .github/workflows/release.yml   # CI/CD: validate (Py 3.12-3.15), build IPK, publish Release
├── scripts/build_ipk.sh            # Universal Architecture:all IPK builder (no toolchains)
├── usr/lib/enigma2/python/Plugins/Extensions/LukaConnect/
│   ├── *.py                        # Pure-Python plugin source modules
│   ├── icon_*.png                  # Plugin icons (FHD / WQHD)
│   └── skins/                      # Flags, quality icons, key bars & Modern Player assets
├── myinstaller.sh                  # Receiver installer (pulls from latest GitHub Release)
├── update.json                     # Online update manifest checked by updater.py
└── README.md
```

---

## Automated Releases (CI/CD Workflow)

Every push to `main` touching the plugin source, `scripts/build_ipk.sh`, `update.json`, `myinstaller.sh`, or `.github/workflows/release.yml` (as well as any `v*` tag or manual `workflow_dispatch`) triggers the **Validate, Build IPK & Publish GitHub Release** workflow:

1. Compiles every `.py` module across Python **3.12, 3.13, 3.14, and 3.15** with `SyntaxWarning` treated as an error.
2. Runs AST checks for removed/deprecated Python 3.15 stdlib APIs and verifies `res_utils.PLUGIN_VERSION == update.json["version"]`.
3. Validates POSIX shell syntax for `myinstaller.sh` and `scripts/build_ipk.sh`.
4. Builds both the versioned IPK (`enigma2-plugin-extensions-lukaconnect_<VERSION>_all.ipk`) and the stable alias (`enigma2-plugin-extensions-lukaconnect_all.ipk`) plus `SHA256SUMS.txt`.
5. Publishes/updates the GitHub Release `v<VERSION>` with full release notes, compatibility table, checksums, and install commands.

To build locally on Linux/WSL:

```bash
bash scripts/build_ipk.sh
```

---

## License

GPL-2.0 — Maintained by **MNASR** ([popking159](https://github.com/popking159/lukaconnect)).
