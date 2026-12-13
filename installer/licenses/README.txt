Murmur Desktop

The app's MIT license is in the installation directory. The packages used
to build it have their own terms. This directory includes license notices
from the Python build environment, including some build-only tools.

The x64 build uses dynamically linked PySide6 and Qt under the GNU Lesser
General Public License version 3. See LGPL-3.0-only.txt and GPL-3.0-only.txt.
The libraries are separate files in _internal and can be replaced with
compatible builds. The sources for Qt and PySide are available from Qt:
https://download.qt.io/archive/qt/6.12/6.12.1/
https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/
Qt WebEngine includes Chromium and third-party software:
https://doc.qt.io/qt-6/qtwebengine-licensing.html

Murmur source and build instructions:
https://github.com/rohitsinghcoder/murmur-desktop
Speech recognition runtime:
https://github.com/k2-fsa/sherpa-onnx
The speech model downloads separately during setup.
