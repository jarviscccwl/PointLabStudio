"""Prepare the embedded Windows setup resources and application archive."""

import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer


def render_installer(work):
    resources = Path(__file__).resolve().parents[1] / "resources"
    logo = QSvgRenderer(str(resources / "app.svg"))
    art = QImage(str(Path(__file__).with_name("installer-art.png")))
    if not logo.isValid() or art.isNull():
        raise ValueError("Missing PointLab artwork")
    width, height = 1200, 384
    canvas = QImage(width, height, QImage.Format_RGB32)
    painter = QPainter(canvas)
    painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    area = QRectF(0, 0, width, width * art.height() / art.width())
    area.moveCenter(QRectF(canvas.rect()).center())
    painter.drawImage(area, art)
    logo.render(painter, QRectF(66, 54, 65, 65))
    font = QFont("Segoe UI")
    font.setPixelSize(82)
    font.setWeight(QFont.DemiBold)
    painter.setFont(font)
    painter.setPen(QColor("#eff7ff"))
    painter.drawText(62, 223, "PointLab")
    font.setPixelSize(36)
    font.setWeight(QFont.Light)
    font.setLetterSpacing(QFont.AbsoluteSpacing, 11)
    painter.setFont(font)
    painter.setPen(QColor("#b9d9f4"))
    painter.drawText(68, 291, "STUDIO")
    painter.end()
    if not canvas.save(str(work / "Header.bmp")):
        raise OSError("Could not render the installer header")


if __name__ == "__main__":
    payload, work = map(Path, sys.argv[1:3])
    files = sorted(p for p in payload.rglob("*") if p.is_file())
    if len(sys.argv) == 4:
        app = QGuiApplication([])
        render_installer(work)
        (work / "Version.cs").write_text(
            f'[assembly: System.Reflection.AssemblyVersion("{sys.argv[3]}.0")]\n'
            f'[assembly: System.Reflection.AssemblyInformationalVersion("{sys.argv[3]}")]\n',
            encoding="utf-8")
        (work / "Files.txt").write_text(
            "".join(f"{p.relative_to(payload)}\n" for p in files), encoding="utf-8")
    else:
        with ZipFile(work / "Payload.zip", "w", ZIP_DEFLATED, compresslevel=6) as archive:
            for item in files:
                archive.write(item, item.relative_to(payload))
            archive.write(work / "Uninstall.exe", "Uninstall.exe")
