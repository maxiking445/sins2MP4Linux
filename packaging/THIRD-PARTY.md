# Bundled components

Release builds include Python, PySide6/Qt and the libraries selected by
PyInstaller. These components retain their own licenses; the app's MIT license
does not replace them.

The build collects Python distribution metadata/licenses, Qt wheel license files,
notices for collected system libraries. The
frozen distribution keeps libraries separate so compatible replacements can be
used. `BUILD-DEPENDENCIES.txt` records the build dependencies.

Upstream projects and source:

- Python: https://www.python.org/downloads/source/
- PySide6: https://code.qt.io/cgit/pyside/pyside-setup.git/
- Qt: https://download.qt.io/official_releases/qt/
- PyInstaller: https://github.com/pyinstaller/pyinstaller (bootloader exception permits distribution)

The Linux packages target x86-64 desktops. The AppImage bundles the application
runtime, but uses host glibc, display drivers, fonts and system trust certificates.
CI builds on Ubuntu 22.04; older glibc systems and ARM are not supported.
