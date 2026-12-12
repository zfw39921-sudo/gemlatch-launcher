"""Reusable WebCodex-style widgets: StatusPill, McpUrlBar, WorkspaceRow, Console."""

from __future__ import annotations

from datetime import datetime
import html
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from launcher.config_store import build_mcp_url
from launcher.models import WorkspaceItem
from launcher.ui.theme import ThemePalette


class SmoothCheckBox(QCheckBox):
    """Anti-aliased HiDPI checkbox with crisp vector checkmark in light & dark mode."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._hovered = False

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def sizeHint(self) -> QSize:
        fm = QFontMetrics(self.font())
        text_w = fm.horizontalAdvance(self.text()) if self.text() else 0
        h = max(20, fm.height() + 4)
        return QSize(18 + (8 + text_w if text_w else 0), h)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        box_size = 16.0
        y = (self.height() - box_size) / 2.0
        box = QRectF(1.0, y, box_size, box_size)

        pal = QApplication.palette()
        enabled = self.isEnabled()
        checked = self.isChecked()
        accent = pal.highlight().color()
        is_dark = pal.window().color().lightness() < 128

        if checked and enabled:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(accent)
            p.drawRoundedRect(box, 4.0, 4.0)
            # Draw crisp white checkmark
            pen = QPen(QColor("#FFFFFF"))
            pen.setWidthF(2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.drawLine(
                QPointF(box.left() + 3.8, box.top() + 8.3),
                QPointF(box.left() + 6.8, box.top() + 11.4),
            )
            p.drawLine(
                QPointF(box.left() + 6.8, box.top() + 11.4),
                QPointF(box.left() + 12.2, box.top() + 5.0),
            )
        else:
            bg = (
                QColor("#1D2330" if is_dark else "#F2F4F7")
                if not enabled
                else QColor("#161B24" if is_dark else "#FFFFFF")
            )
            border = (
                accent
                if (self._hovered and enabled)
                else QColor("#364152" if is_dark else "#CBD5E1")
            )
            p.setBrush(bg)
            pen = QPen(border)
            pen.setWidthF(1.4)
            p.setPen(pen)
            p.drawRoundedRect(box, 4.0, 4.0)

        if self.text():
            text_color = (
                QColor("#6B7280" if is_dark else "#98A2B3")
                if not enabled
                else QColor("#D1D5DB" if is_dark else "#344054")
            )
            p.setPen(text_color)
            text_rect = QRectF(
                box.right() + 7.0, 0.0, self.width() - box.right() - 7.0, self.height()
            )
            p.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self.text(),
            )
        p.end()


class _DotWidget(QWidget):
    """Crisp anti-aliased status dot."""

    def __init__(self, color: str = "#98A2B3", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color = QColor(color)
        self.setFixedSize(10, 10)

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._color)
        p.drawEllipse(1, 1, 8, 8)
        p.end()


class StatusPill(QFrame):
    """Rounded status badge showing indicator dot + title + state label."""

    def __init__(self, prefix: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._prefix = prefix
        self._state = "neutral"
        self._text = "检测中"

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 5, 11, 5)
        layout.setSpacing(7)

        self._dot = _DotWidget()
        self._label = QLabel()
        self._label.setTextFormat(Qt.TextFormat.PlainText)

        layout.addWidget(self._dot)
        layout.addWidget(self._label)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def set_status(
        self,
        state: str,
        text: str,
        theme: ThemePalette,
        tooltip: str = "",
    ) -> None:
        """state: 'success' | 'warn' | 'neutral'"""
        self._state = state
        self._text = text
        self._label.setText(f"{self._prefix} · {text}")
        if tooltip:
            self.setToolTip(tooltip)

        if state == "success":
            dot, bg, border, fg = (
                theme.success_dot,
                theme.success_bg,
                theme.success_border,
                theme.success_text,
            )
        elif state == "warn":
            dot, bg, border, fg = (
                theme.warn_dot,
                theme.warn_bg,
                theme.warn_border,
                theme.warn_text,
            )
        else:
            dot, bg, border, fg = (
                theme.neutral_dot,
                theme.neutral_bg,
                theme.neutral_border,
                theme.neutral_text,
            )

        self._dot.set_color(dot)
        self.setStyleSheet(
            f"StatusPill {{ background-color: {bg}; border: 1px solid {border}; border-radius: 13px; }}"
        )
        self._label.setStyleSheet(
            f"color: {fg}; font-size: 12px; font-weight: 600; background: transparent;"
        )


class McpUrlBar(QFrame):
    """Displays masked MCP URL with reveal toggle and one-click full copy."""

    copied = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SubtlePanel")
        self._domain = ""
        self._secret_key: str | None = None
        self._error_msg = ""
        self._revealed = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 10, 8)
        layout.setSpacing(8)

        tag = QLabel("MCP 地址")
        tag.setObjectName("MutedText")
        tag.setStyleSheet("font-weight: 700;")

        self._url_edit = QLineEdit()
        self._url_edit.setObjectName("UrlDisplay")
        self._url_edit.setReadOnly(True)
        self._url_edit.setPlaceholderText("尚未读取到 secret.key")

        self._reveal_btn = QPushButton("显示")
        self._reveal_btn.setObjectName("GhostButton")
        self._reveal_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reveal_btn.setToolTip("临时明文显示或脱敏隐藏密钥")
        self._reveal_btn.clicked.connect(self._toggle_reveal)

        self._copy_btn = QPushButton("复制 MCP 地址")
        self._copy_btn.setObjectName("PrimaryButton")
        self._copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_btn.clicked.connect(self.copy_full_url)

        layout.addWidget(tag)
        layout.addWidget(self._url_edit, 1)
        layout.addWidget(self._reveal_btn)
        layout.addWidget(self._copy_btn)

        self._reset_timer = QTimer(self)
        self._reset_timer.setSingleShot(True)
        self._reset_timer.timeout.connect(self._restore_copy_label)

    def update_credentials(
        self, domain: str, secret_key: str | None, error_msg: str = ""
    ) -> None:
        self._domain = domain
        self._secret_key = secret_key
        self._error_msg = error_msg
        self._refresh_display()

    def full_url(self) -> str:
        if not self._secret_key or not self._domain:
            return ""
        return build_mcp_url(self._domain, self._secret_key, masked=False)

    def _refresh_display(self) -> None:
        if not self._domain.strip():
            self._url_edit.setText("")
            self._url_edit.setPlaceholderText(
                "请先点击右上角「配置」填写你的公网域名（如 https://mcp.你的域名.com）"
            )
            self._copy_btn.setEnabled(False)
            self._reveal_btn.setEnabled(False)
            return

        if not self._secret_key:
            self._url_edit.setText("")
            self._url_edit.setPlaceholderText(
                "尚未生成 secret.key — 首次点击「启动服务」后将自动生成并显示完整地址"
            )
            self._copy_btn.setEnabled(False)
            self._reveal_btn.setEnabled(False)
            return

        shown = build_mcp_url(
            self._domain, self._secret_key, masked=not self._revealed
        )
        self._url_edit.setText(shown)
        self._url_edit.setCursorPosition(0)
        self._copy_btn.setEnabled(True)
        self._reveal_btn.setEnabled(True)
        self._reveal_btn.setText("隐藏" if self._revealed else "显示")

    def _toggle_reveal(self) -> None:
        self._revealed = not self._revealed
        self._refresh_display()

    def copy_full_url(self) -> bool:
        url = self.full_url()
        if not url:
            return False
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(url)
        self._copy_btn.setText("已复制 ✓")
        self._copy_btn.setObjectName("SuccessButton")
        self._copy_btn.style().unpolish(self._copy_btn)
        self._copy_btn.style().polish(self._copy_btn)
        self._reset_timer.start(1800)
        self.copied.emit("完整 MCP 地址已复制到剪贴板")
        return True

    def _restore_copy_label(self) -> None:
        self._copy_btn.setText("复制 MCP 地址")
        self._copy_btn.setObjectName("PrimaryButton")
        self._copy_btn.style().unpolish(self._copy_btn)
        self._copy_btn.style().polish(self._copy_btn)


class WorkspaceRowWidget(QFrame):
    """Single project entry supporting primary (--root) and read-only (--read-root)."""

    primary_requested = Signal(str)
    read_only_toggled = Signal(str, bool)
    open_folder_requested = Signal(str)
    remove_requested = Signal(str)

    def __init__(
        self,
        item: WorkspaceItem,
        is_primary: bool,
        is_live_root: bool,
        is_live_read_root: bool,
        is_live_rw: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._item = item
        self._path = item.path
        self.setObjectName("WorkspaceRowActive" if is_primary else "WorkspaceRow")

        exists = Path(item.path).is_dir()

        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(13, 10, 12, 10)
        root_layout.setSpacing(12)

        # Left column: Primary action / badge
        if is_primary:
            primary_btn = QPushButton("● 主工作区")
            primary_btn.setObjectName("PrimaryButton")
            primary_btn.setFixedWidth(104)
            primary_btn.setToolTip("当前设为主工作区（--root，可读写）")
            primary_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            primary_btn.clicked.connect(lambda: self.primary_requested.emit(self._path))
        else:
            primary_btn = QPushButton("设为主工作区")
            primary_btn.setFixedWidth(104)
            primary_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            primary_btn.setToolTip("切换为当前主工作区（运行中自动毫秒热切）")
            primary_btn.clicked.connect(lambda: self.primary_requested.emit(self._path))

        root_layout.addWidget(primary_btn)

        # Center column: Name + status micro-tags + full path
        info_col = QVBoxLayout()
        info_col.setContentsMargins(0, 0, 0, 0)
        info_col.setSpacing(3)

        top_line = QHBoxLayout()
        top_line.setContentsMargins(0, 0, 0, 0)
        top_line.setSpacing(6)

        name_lbl = QLabel(item.display_name())
        name_lbl.setObjectName("WorkspaceName")
        name_lbl.setMinimumWidth(0)
        top_line.addWidget(name_lbl)

        if is_live_root:
            live_tag = QLabel("网关当前生效")
            live_tag.setObjectName("TagLive")
            top_line.addWidget(live_tag)
        elif is_live_read_root:
            ro_live_tag = QLabel("已挂载读写" if is_live_rw else "已挂载只读")
            ro_live_tag.setObjectName("TagLive" if is_live_rw else "TagAccent")
            top_line.addWidget(ro_live_tag)

        if not exists:
            missing_tag = QLabel("目录不存在")
            missing_tag.setObjectName("TagMissing")
            top_line.addWidget(missing_tag)

        top_line.addStretch(1)

        path_lbl = QLabel()
        path_lbl.setObjectName("WorkspacePath")
        path_lbl.setToolTip(item.path)
        self._path_lbl = path_lbl
        self._full_path = item.path
        path_lbl.setMinimumWidth(0)
        path_lbl.setText(item.path)
        path_lbl.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )

        info_col.addLayout(top_line)
        info_col.addWidget(path_lbl)
        root_layout.addLayout(info_col, 1)

        # Right column: Collaborative read/write checkbox + Explorer + Delete
        ro_check = SmoothCheckBox("协同读写")
        ro_check.setChecked(item.read_only and not is_primary)
        if is_primary:
            ro_check.setEnabled(False)
            ro_check.setToolTip("主工作区默认拥有完整读写权限")
        else:
            ro_check.setCursor(Qt.CursorShape.PointingHandCursor)
            ro_check.setToolTip(
                "勾选后将自动开启跨目录读写权限（--unrestricted-fs + 目录挂载），"
                "Gemini 可直接读取与修改该目录，写入前仍会弹 Allow/Deny 确认"
            )
            ro_check.toggled.connect(
                lambda checked: self.read_only_toggled.emit(self._path, checked)
            )

        open_btn = QPushButton("打开目录")
        open_btn.setObjectName("GhostButton")
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.setToolTip("在 Windows 资源管理器中打开此文件夹")
        open_btn.setEnabled(exists)
        open_btn.clicked.connect(lambda: self.open_folder_requested.emit(self._path))

        del_btn = QPushButton("移除")
        del_btn.setObjectName("DangerGhostButton")
        del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        del_btn.setToolTip("从列表中移除此工作区（不会删除磁盘上的文件）")
        del_btn.clicked.connect(lambda: self.remove_requested.emit(self._path))

        root_layout.addWidget(ro_check)
        root_layout.addWidget(open_btn)
        root_layout.addWidget(del_btn)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        fm = QFontMetrics(self._path_lbl.font())
        avail = max(120, self._path_lbl.width() - 8)
        self._path_lbl.setText(
            fm.elidedText(self._full_path, Qt.TextElideMode.ElideMiddle, avail)
        )


class CollapsibleConsole(QFrame):
    """Collapsible Runtime Console drawer capturing gemlatch stdout/stderr."""

    toggled = Signal(bool)
    copied = Signal(str)

    def __init__(self, expanded: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._expanded = expanded
        self._line_count = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)

        self._toggle_btn = QPushButton()
        self._toggle_btn.setObjectName("GhostButton")
        self._toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._toggle_btn.clicked.connect(self.toggle)

        self._count_lbl = QLabel("0 行")
        self._count_lbl.setObjectName("SectionHint")

        self._copy_btn = QPushButton("复制日志")
        self._copy_btn.setObjectName("GhostButton")
        self._copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_btn.clicked.connect(self._copy_logs)

        self._clear_btn = QPushButton("清空")
        self._clear_btn.setObjectName("GhostButton")
        self._clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_btn.clicked.connect(self.clear)

        header.addWidget(self._toggle_btn)
        header.addWidget(self._count_lbl)
        header.addStretch(1)
        header.addWidget(self._copy_btn)
        header.addWidget(self._clear_btn)

        self._editor = QPlainTextEdit()
        self._editor.setObjectName("RuntimeConsole")
        self._editor.setReadOnly(True)
        self._editor.setMaximumBlockCount(2000)
        self._editor.setMinimumHeight(125)
        self._editor.setMaximumHeight(165)
        self._editor.setPlaceholderText("暂无运行日志。启动服务或切换工作区后，实时输出将显示在这里...")

        layout.addLayout(header)
        layout.addWidget(self._editor)

        self._apply_expanded_state()

    @property
    def is_expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool) -> None:
        if self._expanded == expanded:
            return
        self._expanded = expanded
        self._apply_expanded_state()
        self.toggled.emit(self._expanded)

    def toggle(self) -> None:
        self.set_expanded(not self._expanded)

    def _apply_expanded_state(self) -> None:
        arrow = "▾" if self._expanded else "▸"
        self._toggle_btn.setText(f"{arrow}  实时运行日志 (Runtime Console)")
        self._editor.setVisible(self._expanded)
        self._copy_btn.setVisible(self._expanded)
        self._clear_btn.setVisible(self._expanded)

    def append_log(self, level: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        color_map = {
            "info": "#7DD3FC",
            "success": "#4ADE80",
            "warn": "#FBBF24",
            "error": "#F87171",
            "stdout": "#E2E8F0",
            "stderr": "#CBD5E1",
        }
        tag_map = {
            "info": "INFO",
            "success": "OK",
            "warn": "WARN",
            "error": "ERR",
            "stdout": "OUT",
            "stderr": "LOG",
        }
        color = color_map.get(level, "#D8DEE9")
        tag = tag_map.get(level, "LOG")
        escaped = html.escape(message)
        line_html = (
            f'<span style="color:#64748B;">[{ts}]</span> '
            f'<span style="color:{color}; font-weight:600;">[{tag}]</span> '
            f'<span style="color:{color if level in ("error", "warn", "success") else "#E5E7EB"};">'
            f"{escaped}</span>"
        )
        sb = self._editor.verticalScrollBar()
        at_bottom = sb.value() >= sb.maximum() - 4
        self._editor.appendHtml(line_html)
        if at_bottom:
            sb.setValue(sb.maximum())
        self._line_count = min(2000, self._line_count + 1)
        self._count_lbl.setText(f"{self._line_count} 行")

    def clear(self) -> None:
        self._editor.clear()
        self._line_count = 0
        self._count_lbl.setText("0 行")

    def _copy_logs(self) -> None:
        text = self._editor.toPlainText()
        if not text:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        self.copied.emit("运行日志已复制到剪贴板")
