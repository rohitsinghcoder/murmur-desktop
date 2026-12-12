"""Murmur's logo, window frame and tray menu style. The window itself is HTML (ui/web)."""
import ctypes
import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
from PySide6.QtGui import (QColor, QFontDatabase, QIcon, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPixmap)

# Window background per theme, matching --bg in web/style.css.
BG = {"dark": "#191a1d", "light": "#fffefd"}
FONTS = Path(__file__).resolve().parent / "web" / "fonts"

# The Home waveform, on a dark tile for contrast against either Windows theme.
BAR_HEIGHTS = [12, 30, 18, 26, 10]
ACCENT = "#ff895d"
DIMMED = "#949495"


def logo_image(size: int, gray=False) -> QImage:
    img = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    s = float(size)
    tile = QPainterPath()
    tile.addRoundedRect(QRectF(0, 0, s, s), s * 0.25, s * 0.25)
    grad = QLinearGradient(0, 0, 0, s)
    grad.setColorAt(0, QColor("#333438"))
    grad.setColorAt(1, QColor("#191a1d"))
    p.fillPath(tile, grad)

    unit = s / 44
    w = 5 * unit
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(DIMMED if gray else ACCENT))
    for i, height in enumerate(BAR_HEIGHTS):
        h = height * unit
        x = (5.5 + 7 * i) * unit
        p.drawRoundedRect(QRectF(x, (s - h) / 2, w, h), w / 2, w / 2)
    p.end()
    return img


def load_fonts():
    """Registers the bundled Geist fonts with Qt (the web view loads its own copies)."""
    for name in ("Geist-Variable.ttf", "GeistMono-Variable.ttf"):
        QFontDatabase.addApplicationFont(str(FONTS / name))


def logo_icon(gray=False) -> QIcon:
    """The logo drawn separately at each size, so small ones (tray, title bar) stay crisp."""
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(QPixmap.fromImage(logo_image(size, gray)))
    return icon


def write_ico(path, sizes=(16, 20, 24, 32, 40, 48, 64, 128, 256)):
    """Writes the logo as a multi-size .ico (PNG-compressed entries), for shortcuts."""
    images = []
    for size in sizes:
        data = QByteArray()
        buf = QBuffer(data)
        buf.open(QIODevice.WriteOnly)
        logo_image(size).save(buf, "PNG")
        images.append((size, bytes(data)))
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, png in images:
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset)
        offset += len(png)
        blobs += png
    with open(path, "wb") as f:
        f.write(header + entries + blobs)


def system_theme() -> str:
    """Windows' app theme (Settings > Personalization > Colors)."""
    from PySide6.QtGui import QGuiApplication
    return "light" if QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Light else "dark"


def title_bar(widget, theme: str):
    """The window frame's dark or light mode on Windows 10/11 (its border and system menu). The
    title bar itself is drawn by the page (see frame.py)."""
    hwnd = int(widget.winId())
    dark = ctypes.c_int(theme == "dark")
    ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))


# The tray menu, harmonised with the menus in web/style.css.
_MENU = """
QMenu {{ background: {bg}; color: {text}; border: 1px solid {line}; border-radius: 12px; padding: 5px; }}
QMenu::item {{ padding: 7px 22px 7px 12px; border-radius: 8px; }}
QMenu::item:selected {{ background: {hover}; }}
QMenu::item:disabled {{ color: {dim}; }}
QMenu::separator {{ height: 1px; background: {line}; margin: 4px 8px; }}
"""
_MENU_COLORS = {
    "dark": {"bg": "#202125", "text": "#f6f4ef", "line": "#303136", "hover": "#303035", "dim": "#a3a3ac"},
    "light": {"bg": "#ffffff", "text": "#242421", "line": "#e8e5e0", "hover": "#efede8", "dim": "#73726c"},
}


def menu_stylesheet(theme: str) -> str:
    return _MENU.format(**_MENU_COLORS[theme])
