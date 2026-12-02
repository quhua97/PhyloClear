"""Regenerate assets/splash.png (0.72).

Layout mirrors the 0.70/0.71 native splash: 600x280, teal top bar, light background,
rounded app icon on the left, product name + full expansion on the right, and a
loading line at the bottom.

0.72 changes (user request):
  * Subtitle is now the full name in English (was the Chinese "系统发育可视化工具"):
    "Phylogenetic tree Customization, Layout, Editing, Analysing & Rendering"
    split over two lines so it fits the 600px canvas.
  * The "PhyloClear" wordmark is vertically centred against the icon (previously
    it sat ~13px too low).

Run with the workspace .venv_full (PySide6 available):
  QT_QPA_PLATFORM=offscreen ../.venv_full/Scripts/python.exe assets/make_splash.py
"""

import os

from PySide6.QtCore import Qt, QRect, QRectF
from PySide6.QtGui import (QGuiApplication, QImage, QPainter, QColor, QFont,
                           QFontMetrics, QFontDatabase)


W, H = 600, 280
BG = QColor("#F4F7FA")
BAR = QColor("#0891B2")
TITLE = QColor("#0F172A")
SUBTITLE = QColor("#475569")
LOADING = QColor("#0891B2")

ICON_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "PhyloClear.png")
OUT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "splash.png")


def _load_fonts():
    """Offscreen Qt has an empty font database; register the system TTFs."""
    for name in ("arial.ttf", "arialbd.ttf", "msyh.ttc"):
        QFontDatabase.addApplicationFont(os.path.join(r"C:\Windows\Fonts", name))


def _font(pixel_size, bold=False, family="Arial"):
    f = QFont(family)
    f.setPixelSize(pixel_size)
    f.setBold(bold)
    return f


def main():
    app = QGuiApplication.instance() or QGuiApplication([])
    _load_fonts()

    img = QImage(W, H, QImage.Format_ARGB32)
    img.fill(BG)

    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)

    # Top teal bar (4 px, matching 0.70/0.71).
    p.fillRect(QRect(0, 0, W, 4), BAR)

    # Rounded app icon on the left (from the 256px master, drawn at 80x80).
    icon = QImage(ICON_FILE)
    icon = icon.scaled(80, 80, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    icon_rect = QRectF(28, 40, 80, 80)
    p.drawImage(icon_rect, icon)

    # Wordmark: vertically centred against the icon (icon centre y = 80).
    title_font = _font(34, bold=True)
    p.setFont(title_font)
    p.setPen(TITLE)
    fm = QFontMetrics(title_font)
    title_text = "PhyloClear"
    title_w = fm.horizontalAdvance(title_text)
    title_y = 40 + (80 - fm.height()) // 2 + fm.ascent()
    p.drawText(135, title_y, title_text)

    # Full name as the subtitle, two lines under the wordmark.
    sub_font = _font(12)
    p.setFont(sub_font)
    p.setPen(SUBTITLE)
    sub_lines = [
        "Phylogenetic tree Customization,",
        "Layout, Editing, Analysing & Rendering",
    ]
    fm_sub = QFontMetrics(sub_font)
    sub_y = title_y + 22
    for line in sub_lines:
        p.drawText(135, sub_y, line)
        sub_y += fm_sub.height() + 1

    # Loading line at the bottom left.
    load_font = _font(14, family="Microsoft YaHei")
    p.setFont(load_font)
    p.setPen(LOADING)
    p.drawText(28, 248, "正在启动 PhyloClear，请稍候...")

    p.end()
    img.save(OUT_FILE)
    print("saved:", OUT_FILE, img.width(), "x", img.height())


if __name__ == "__main__":
    main()
