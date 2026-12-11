# Developing Pickup

## Run from source

Run these commands in PowerShell with 64-bit Python 3.11 or later.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev,build,media]'
.\.venv\Scripts\python.exe -m grabivy
```

`scripts\prepare_windows_tools.ps1 -SkipCompiler` prepares the media executables in `.build-tools/bin`. Pickup also searches the project’s `bin` folder and `PATH`.

Run the tests with `.\.venv\Scripts\python.exe -m pytest` from the project directory.

## Build the Windows packages

Use 64-bit Python with the project’s `build` extra and Inno Setup 6.

```powershell
.\scripts\prepare_windows_tools.ps1 -CompilerOnly
.\scripts\build_windows.ps1
.\scripts\build_windows.ps1 -SingleFile
```

- `release/PDM-Setup.exe` installs Pickup for the current Windows user and adds a Start menu shortcut.
- `dist/Pickup/Pickup.exe` launches the standalone build. Keep the `_internal` directory alongside it.
- `dist/PDM-Portable.exe` packages the app in one executable and extracts the runtime on launch.

Use `-SkipInstaller` to build only the standalone app, `-InstallerOnly` to package an existing standalone build, or `-InnoCompiler` to provide a specific Inno Setup compiler. These packages target x64 Windows 10 version 1809 and later and are unsigned. See the [release checklist](RELEASING.md) for verification and publishing.

## Repository layout

| Path | Contents |
| --- | --- |
| [grabivy/](../grabivy/) | Desktop UI, download engines, persistent queue, and local converter |
| [tests/](../tests/) | Engine, queue, and desktop workflow tests |
| [scripts/](../scripts/) | Windows dependency preparation and packaging |
| [installer/](../installer/) | Inno Setup configuration and third-party notices |
| [docs/](./) | User guide, screenshots, and release checklist |

Pickup moves the application profile from the former Grabivy directory on first launch after an upgrade. The profile contains settings, queue entries, history, and cached tools.
