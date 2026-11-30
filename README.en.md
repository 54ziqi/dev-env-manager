# DevBox — Windows Multi-Version Development Environment Manager

> A graphical tool to download, install and switch **Java / Node.js / Python / PHP / Maven / MySQL / Redis / Neo4j** on Windows, with multi-instance service management for MySQL, Redis and Neo4j.

- **Author**: 子柒 (Ziqi)
- **License**: [MIT](./LICENSE)
- **Platform**: Windows 10 / 11 (x64)
- **Version**: 2.0.1
- **Tech stack**: Python 3 (standard library for the business layer) + PySide6 (Qt UI) · PyInstaller · NSIS · Authenticode signing

🇨 中文文档：[README.md](./README.md)

---

## 📥 Downloads

Grab the latest build from the [`release/`](./release/) folder — **one sub-folder per version** (the folder name is the version, containing both artifacts):

- **Installer**: `release/<version>/DevBox-Setup-<version>.exe`
- **Portable**: `release/<version>/DevBox-<version>.zip` (unzip and double-click `DevBox.exe`)

See [release/CHANGELOG.md](./release/CHANGELOG.md) for version history. All artifacts are Authenticode-signed (publisher CN=子柒).

## ✨ Highlights

- **Coexisting versions with instant switching** — each version is installed independently; a `shim` forwarding script + `shim.cfg` act as a transparent proxy for global commands. Switching a version only rewrites config — no reinstall, no PATH edits.
- **Mirror-first downloads** — multiple candidate sources (domestic mirrors first, official fallback), resumable downloads with automatic retries, and post-download archive validation (zip integrity + required files) to prevent wrong/corrupted packages.
- **MySQL service management** — per-version isolated instances (own port / service name / data dir / config dir): initialize instance, install/start/stop/uninstall the Windows service, change & reset the root password, create users, and extract & copy the initial temporary password from the error log. The service page has its own "managed version" dropdown that auto-associates with the running instance on entry.
- **Redis service management** — per-version instances with install/start/stop/uninstall, memory limit (`maxmemory`) and access password (`requirepass`). Community 6.x+ builds are registered via `sc create` (`RedisService.exe -c <conf>`); the same managed-version dropdown and running-version auto-association apply.
- **Neo4j service + JVM dependency management** — per-version instances with dedicated Bolt/HTTP ports and `NEO4J_CONF`, initial password setup, service install/start/stop/restart/uninstall, password change & recovery (official disable-auth-on-localhost flow), database creation/listing, browser shortcut. The app validates the Neo4j version against the current JDK using the official JVM requirements table, injects `JAVA_HOME` into every native batch call, and can re-sync the JDK into the installed Windows service.
- **Stop-old-start-new on every switch path** — set-as-current, quick-switch dropdown, double-click and download-install all stop the previous version's service and clean leftover processes before starting the new one, avoiding port/instance conflicts.
- **Thorough uninstall + residual cleanup** — removing a version cleans up Windows services, leftover processes, install/instance directories, download cache, the active flag and stale user environment variables (`*_HOME`); a residual list is shown before uninstalling.
- **Runtime administrator privileges** — requests UAC elevation on startup (manifest `requireAdministrator` plus runtime self-elevation) so service operations and system PATH writes work.
- **Keeps the C: drive clean** — all downloads, extracted versions, configs and logs live under `D:\环境管理\data`.
- **Chinese-friendly GUI** — built on PySide6 (Qt Widgets) with light/dark themes, a custom window icon, whole-row selection highlight (no dotted focus rect), and password visibility toggles.

## 🗣️ Languages

The codebase is overwhelmingly **Python 3** (standard library for business logic, PySide6 for the UI), with the Windows installer written in **NSIS** and version-switching shims in **Batch / PowerShell**. Docs are bilingual (Chinese / English Markdown).

| Language | Role | Share (GitHub Linguist) |
|------|------|:--:|
| Python | Core logic (`app/`), GUI (`app/ui/`), build script | ~97.7% |
| NSIS | Windows installer wizard (`installer/DevBox.nsi`) | ~2.0% |
| Batchfile / PowerShell | shim forwarding scripts (`shim_templates/`) | ~0.2% |

> Zero third-party runtime dependencies (PySide6 is the UI library); PyInstaller is build-only. Binary installers are not committed — see each version's Release assets.

## 🧰 Supported Environments

| Environment | Source | Service management |
|------|------|:--:|
| Java | Eclipse Temurin (Adoptium) | — |
| Node.js | nodejs.org official builds | — |
| Python | Windows embeddable packages | — |
| PHP | Windows NTS builds | — |
| Maven | Apache official archive | — |
| MySQL | Community winx64 zip | ✅ multi-instance service + init + password |
| Redis | Official version numbers + Windows builds (tporadowski / MicrosoftArchive / redis-windows) | ✅ multi-instance service + memory + password |
| Neo4j | Official Windows zip (Community / Enterprise, **requires an external JDK**) | ✅ multi-instance service + JVM validation + init/password/database |

> Neo4j notes: the official JVM matrix is 3.x→Java 8, 4.x→Java 11, 5.x→Java 17 (5.14/5.26 LTS also 21), 2025.01→21, 2025.10+→21/25. The default user is always `neo4j`; `set-initial-password` must run before the first startup (`dbms set-initial-password` from 5.3). `CREATE DATABASE` is Enterprise-only — Community Edition has exactly one standard database. The official `dist.neo4j.org` CDN blocks requests from mainland China (HTTP 403), so use a custom download base in Settings or import a manually downloaded zip. See [README.md](./README.md#-neo4j-专项说明) for details.

## 🚀 Getting Started

### As an end user

1. Download and run `DevBox-Setup.exe`, choose an install location (a non-system drive such as `D:\DevBox` is recommended).
2. Allow the UAC prompt on first launch.
3. Pick an environment on the left → "Download" tab to refresh & download → "Installed" tab, then "Set as current".
4. Open a new terminal; `java -version` / `node -v` / `mvn -v` now point to the selected version.

### Run from source

```bash
# Requires Python 3.9+ and PySide6
pip install -r requirements.txt
python devbox.py
```

> The business layer needs no third-party packages (standard library only); the UI depends on PySide6, and `pyinstaller` in `requirements.txt` is only for packaging.

## 🛠️ Build & Test

```bash
pip install -r requirements.txt   # only needed for packaging (PyInstaller)

python build.py --clean           # full pipeline: PyInstaller -> sign -> zip -> NSIS installer -> sign
python build.py --no-nsis         # skip the NSIS installer
python build.py --nsis-only       # regenerate installer only (reuse existing dist)

python -m unittest tests.test_devbox   # business regression tests
python -m unittest tests.test_neo4j    # Neo4j / JDK dependency regression tests
python -m unittest tests.test_ui       # UI interaction tests (offscreen, no display needed)
```

Artifacts are produced under `dist/`: `DevBox/` (portable folder), `DevBox.zip`, and `DevBox-Setup.exe` (Authenticode-signed, publisher CN=子柒).

## 🖥️ Interface

| Tab | Purpose |
|-----|---------|
| Installed | List installed versions; single-click selects a row with a light-blue highlight, the current version stays green/bold; "Set as current" / quick-switch dropdown / double-click; import local zip; scan system; uninstall (with residual cleanup) |
| Download | Refresh online version list, download and install (auto set-as-current with stop-old-start-new) |
| MySQL Service | "Managed version" dropdown auto-associates the running instance; initialize, install/start/stop/uninstall service, change/reset root password, create user, view temporary password |
| Redis Service | "Managed version" dropdown auto-associates the running instance; install/start/stop/uninstall service, set memory limit, set access password |
| Neo4j Service | Required vs. current JDK and compatibility; initial password setup, service install/start/stop/restart/uninstall, sync JDK into service, change/reset password, create/list databases, open browser |
| Settings | Runtime / shim directories, download source (mirror / official), Neo4j download base, UI theme |

## 🗂️ Data Location

All data defaults to `D:\环境管理\data` (falls back to a `data` folder next to the program if the D: drive is unavailable):

```
D:\环境管理\data\
├── box.json                    # config: installed/current versions, dirs, mirror, theme
├── runtimes\<tool>\<ver>\      # per-version install directories
├── cache\                      # downloaded zip cache
├── shim\                       # shim scripts and shim.cfg
├── mysql\<ver>\                # MySQL instance config (my.ini)
├── redis\<ver>\                # Redis instance config (redis.conf)
├── neo4j-instances\<ver>\      # Neo4j instance dir (neo4j.conf / data / logs)
└── logs\
```

## 🔐 Permissions & Security

- Service install/start/stop and system PATH writes require administrator rights; the app requests UAC elevation on startup.
- Sensitive values (passwords) are masked in logs and the UI and never shown in plaintext.
- Uninstalling a version whose source is "system" only removes the DevBox record — it **never deletes the system install directory or system services**.

## 🏗️ Architecture (`app/`)

| Module | Responsibility |
|--------|----------------|
| `config.py` | Config layer: load/merge/atomically save `box.json`, read/write install records |
| `providers.py` | Per-environment version sources: list versions, build URLs, mirrors, post-install |
| `downloader.py` | Download & extract: chunked/resumable download, multi-source fallback, zip validation, path-traversal guard |
| `env.py` | User environment-variable sync (`JAVA_HOME`, etc.) and stale-entry cleanup |
| `shim.py` | Generate shim scripts and `shim.cfg`, maintain system PATH |
| `systemscan.py` | Read-only scan of system-installed environments |
| `deps.py` | Dependency modeling: tool version → allowed JDK majors, validation and `JAVA_HOME` injection |
| `mysqlsvc.py` | MySQL multi-instance service management (init/service/password/user/switch) |
| `redissvc.py` | Redis multi-instance service management (service/memory/password/switch) |
| `neo4jsvc.py` | Neo4j multi-instance service management (JVM validation/init/service/password/database/switch) |
| `uninstall.py` | Version uninstall and residual cleanup |
| `ui/` | PySide6 GUI: main window / six pages / dialogs / theme tokens / thread bridge |
| `devbox.py` | Entry point: elevation, bootstrap, launch UI |

## ❓ FAQ

- **Commands didn't switch to the new version?** Close all open cmd windows and open a new one (PATH changes apply to new processes).
- **Service operations fail?** Make sure the app runs as administrator (it requests elevation automatically).
- **Garbled Chinese paths in MySQL/Redis config?** `my.ini` / `shim.cfg` are written using the system ANSI code page (GBK); `redis.conf` picks its encoding by build type (GBK for 3.x–5.x ports, UTF-8 for 6.x+ community builds) to match how the native programs read paths.
- **Redis says "service name is invalid"?** The service is not installed yet — click "Install service" first. Community 6.x+ builds register via `sc create`; if an older version failed to install, uninstall the service and reinstall.

## 📝 License

This project is licensed under the [MIT License](./LICENSE).

© 2026 子柒 (Ziqi)
