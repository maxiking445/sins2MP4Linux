<p align="center">
  <img src="assets/sins2-mp-fix-transparent.png" alt="Sins II Multiplayer Patcher logo" width="192">
</p>

<h1 align="center">Sins II Multiplayer Patcher for Linux</h1>

<p align="center">
  <a href="https://github.com/maxiking445/sins2MP4Linux/actions/workflows/ci.yml">
    <img src="https://github.com/maxiking445/sins2MP4Linux/actions/workflows/ci.yml/badge.svg" alt="CI status">
  </a>
  <a href="https://github.com/maxiking445/sins2MP4Linux/actions/workflows/release.yml">
    <img src="https://github.com/maxiking445/sins2MP4Linux/actions/workflows/release.yml/badge.svg" alt="Release workflow status">
  </a>
  <br>
  <img src="https://img.shields.io/github/license/maxiking445/sins2MP4Linux" alt="License">
  <img src="https://img.shields.io/github/v/release/maxiking445/sins2MP4Linux" alt="Latest release">
  <img src="https://img.shields.io/badge/Linux-Steam%20%2B%20Proton-FCC624?logo=linux&logoColor=black" alt="Linux, Steam and Proton">
</p>

## About

Sins of a Solar Empire II can reject multiplayer games between Linux/Proton and Windows players because Proton reports the processor architecture differently. A community workaround sets `"game_client.debug.override_processor_architecture": "AMD64"` in the game's `settings.json`.

Editing that file by hand every time was too tedious for my planned LAN party, so I created this patcher. It finds the Steam/Proton installation, applies the setting, and adds a Steam launch hook that checks and repairs it before each game start. The Stardock launcher can overwrite the setting afterward; the option to skip it with `/nolauncher` is enabled by default. Windows players do not need this patcher.

This tool addresses the architecture check. It cannot guarantee that every multiplayer desync has the same cause.

## How to run

The release packages are for **Linux x86-64** and include Python and the graphical interface. Your friends do not need to install Python.

1. Install and launch Sins of a Solar Empire II through Steam at least once, then close the game and **fully exit Steam**.
2. Download the latest `.AppImage` or `.deb` from the [Releases page](https://github.com/maxiking445/sins2MP4Linux/releases).
3. Open the AppImage, or install the Debian package and open **Sins II Multiplayer Patcher** from your application menu. If your file manager refuses to open the AppImage, mark it as executable in the file properties first.
4. Check the detected installation path. If nothing is found, select your Steam library, Sins II game folder, or Proton prefix with **Browse**. The Proton prefix is normally under `steamapps/compatdata/1575940/pfx`.
5. Leave **Skip the Stardock launcher** enabled unless you need the launcher, then click **Apply patch**. When the app confirms that the patch is ready, start Steam and launch the game normally.

Use **Check status** to verify the setting and Steam launch hook. If you later change Steam libraries, reinstall Steam, or alter the game's launch options, run the patcher again. You do not need to apply the patch before every normal game launch; the hook repairs the setting automatically.

## Build from source

On Linux x86-64, install Python 3, `python3-venv`, `desktop-file-utils`, `curl`, and `dpkg-deb` (usually provided by `dpkg`). Then clone the repository and run:

```bash
./packaging/build-appimage.sh
./packaging/build-deb.sh
```

The build scripts install the pinned Python dependencies into `.build-venv` and write the AppImage, Debian package, and SHA-256 files to `dist/`. To run the interface directly from source instead, install `packaging/requirements-build.txt` in a Python environment and run `python3 sins2_fix.py --gui`.

## AI disclosure

This project was created entirely with AI assistance.

## License

MIT. See [LICENSE](LICENSE). Third-party notices are in [packaging/THIRD-PARTY.md](packaging/THIRD-PARTY.md).
