"""Crisp HiDPI vector icons rendered with QPainter (zero external asset issues)."""

from __future__ import annotations

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
import struct


def create_app_icon(status: str = "idle") -> QIcon:
    """Render a sharp multi-resolution GemLatch desktop & system tray icon.

    status: "running" | "standby" | "stopped" | "idle"
    """
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        s = float(size)
        pad = s * 0.06
        rect = QRectF(pad, pad, s - pad * 2, s - pad * 2)
        radius = s * 0.24

        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0.0, QColor("#2563EB"))
        grad.setColorAt(1.0, QColor("#4F46E5"))
        p.setBrush(grad)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(rect, radius, radius)

        # Draw stylized MCP latch/diamond bridge mark in crisp white
        pen = QPen(QColor("#FFFFFF"))
        pen.setWidthF(max(1.4, s * 0.085))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)

        cx, cy = s * 0.5, s * 0.5
        r = s * 0.23
        diamond = QPainterPath()
        diamond.moveTo(cx, cy - r)
        diamond.lineTo(cx + r, cy)
        diamond.lineTo(cx, cy + r)
        diamond.lineTo(cx - r, cy)
        diamond.closeSubpath()
        p.drawPath(diamond)

        # Inner bright core dot
        p.setBrush(QColor("#93C5FD"))
        p.setPen(Qt.PenStyle.NoPen)
        dot_r = s * 0.075
        p.drawEllipse(QPointF(cx, cy), dot_r, dot_r)

        # Optional status badge dot in bottom-right corner (used for system tray)
        if status in ("running", "standby", "stopped"):
            dot_color = {
                "running": QColor("#22C55E"),
                "standby": QColor("#F59E0B"),
                "stopped": QColor("#94A3B8"),
            }[status]
            badge_r = s * 0.19
            bx = s - pad - badge_r * 0.85
            by = s - pad - badge_r * 0.85
            p.setBrush(QColor("#0F172A"))
            p.drawEllipse(QPointF(bx, by), badge_r * 1.18, badge_r * 1.18)
            p.setBrush(dot_color)
            p.drawEllipse(QPointF(bx, by), badge_r * 0.88, badge_r * 0.88)

        p.end()
        icon.addPixmap(pm)
    return icon


def create_badge_pixmap(size: int = 32) -> QPixmap:
    """Return a crisp pixmap of the app emblem for header display."""
    return create_app_icon("idle").pixmap(size, size)


def save_ico_file(output_path: str) -> None:
    """Export a genuine multi-resolution (16..256px) PNG-in-ICO file for Windows."""
    sizes = (16, 24, 32, 48, 64, 128, 256)
    icon = create_app_icon("idle")
    png_entries: list[tuple[int, bytes]] = []

    for sz in sizes:
        pm = icon.pixmap(sz, sz)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not pm.save(buf, "PNG"):
            raise RuntimeError(f"Failed to encode {sz}px PNG frame for ICO")
        png_entries.append((sz, bytes(buf.data())))

    # Standard Windows ICO header + directory entries + raw PNG payloads
    header = struct.pack("<HHH", 0, 1, len(png_entries))
    offset = 6 + 16 * len(png_entries)
    dir_chunks: list[bytes] = []
    data_chunks: list[bytes] = []
    for sz, data in png_entries:
        dim = 0 if sz >= 256 else sz
        dir_chunks.append(
            struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        )
        data_chunks.append(data)
        offset += len(data)

    with open(output_path, "wb") as f:
        f.write(header)
        for d in dir_chunks:
            f.write(d)
        for p in data_chunks:
            f.write(p)
