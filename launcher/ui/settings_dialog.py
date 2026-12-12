"""Settings & advanced GemLatch flags dialog."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from launcher.models import AppConfig
from launcher.ui.theme import ThemePalette, apply_windows_titlebar_theme
from launcher.ui.widgets import SmoothCheckBox


class SettingsDialog(QDialog):
    """Modal dialog for editing executable paths, domain/port, theme, and opt-in flags."""

    def __init__(
        self,
        config: AppConfig,
        theme: ThemePalette,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = deepcopy(config)
        self.setWindowTitle("启动器与网关配置")
        self.setMinimumWidth(580)
        apply_windows_titlebar_theme(self, theme.is_dark)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(14)

        # Card 1: Paths & Network
        card1 = QFrame()
        card1.setObjectName("Card")
        c1_layout = QVBoxLayout(card1)
        c1_layout.setContentsMargins(16, 14, 16, 14)
        c1_layout.setSpacing(10)

        t1 = QLabel("环境路径与公网隧道")
        t1.setObjectName("SectionTitle")
        c1_layout.addWidget(t1)

        form = QFormLayout()
        form.setSpacing(9)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self._exe_edit = QLineEdit(self._config.gemlatch_exe)
        form.addRow("gemlatch.exe：", self._with_file_browse(self._exe_edit, "可执行文件 (*.exe)"))

        self._allowlist_edit = QLineEdit(self._config.allowlist_path)
        form.addRow(
            "allowlist.toml：",
            self._with_file_browse(self._allowlist_edit, "TOML 配置 (*.toml);;所有文件 (*.*)"),
        )

        self._key_edit = QLineEdit(self._config.key_file_path)
        form.addRow(
            "secret.key：",
            self._with_file_browse(self._key_edit, "密钥文件 (*.key);;所有文件 (*.*)"),
        )

        self._domain_edit = QLineEdit(self._config.public_domain)
        self._domain_edit.setPlaceholderText("https://mcp.example.com")
        form.addRow("公网固定域名：", self._domain_edit)

        net_row = QHBoxLayout()
        net_row.setSpacing(10)
        self._port_spin = QSpinBox()
        self._port_spin.setRange(1024, 65535)
        self._port_spin.setValue(self._config.port)
        self._port_spin.setFixedWidth(100)
        net_row.addWidget(self._port_spin)
        net_hint = QLabel("默认 3006（需与 Cloudflare Tunnel 映射端口一致）")
        net_hint.setObjectName("SectionHint")
        net_row.addWidget(net_hint)
        net_row.addStretch(1)
        form.addRow("本地端口：", net_row)

        self._theme_combo = QComboBox()
        self._theme_combo.addItem("跟随 Windows 系统", "system")
        self._theme_combo.addItem("浅色模式", "light")
        self._theme_combo.addItem("深色模式", "dark")
        idx = self._theme_combo.findData(self._config.theme_mode)
        self._theme_combo.setCurrentIndex(max(0, idx))
        form.addRow("外观主题：", self._theme_combo)

        c1_layout.addLayout(form)

        self._tray_close_cb = SmoothCheckBox("点击右上角关闭按钮时最小化到系统托盘（推荐）")
        self._tray_close_cb.setChecked(self._config.minimize_to_tray_on_close)
        c1_layout.addWidget(self._tray_close_cb)

        root.addWidget(card1)

        # Card 2: Opt-in GemLatch Capabilities
        card2 = QFrame()
        card2.setObjectName("Card")
        c2_layout = QVBoxLayout(card2)
        c2_layout.setContentsMargins(16, 14, 16, 14)
        c2_layout.setSpacing(8)

        t2 = QLabel("高级网关参数（可选，修改后需重启服务生效）")
        t2.setObjectName("SectionTitle")
        c2_layout.addWidget(t2)

        h2 = QLabel("默认仅开启安全的 8 个沙箱工具；以下选项按需勾选：")
        h2.setObjectName("SectionHint")
        c2_layout.addWidget(h2)

        self._cb_read_image = SmoothCheckBox("启用图片读取工具 (--enable-read-image)")
        self._cb_read_image.setChecked(self._config.enable_read_image)

        self._cb_shell = SmoothCheckBox("启用非受限终端执行 (--enable-shell-exec，无自动回滚)")
        self._cb_shell.setChecked(self._config.enable_shell_exec)

        self._cb_delegate = SmoothCheckBox("启用子代理任务总线 (--enable-delegate)")
        self._cb_delegate.setChecked(self._config.enable_delegate)

        self._cb_unrestricted = SmoothCheckBox(
            "强制开启跨目录读写 (--unrestricted-fs，勾选任意「协同读写」目录时也会自动开启)"
        )
        self._cb_unrestricted.setChecked(self._config.unrestricted_fs)

        self._cb_broad_ro = SmoothCheckBox("允许挂载盘符根等宽泛只读目录 (--allow-broad-read-root)")
        self._cb_broad_ro.setChecked(self._config.allow_broad_read_root)

        for cb in (
            self._cb_read_image,
            self._cb_shell,
            self._cb_delegate,
            self._cb_unrestricted,
            self._cb_broad_ro,
        ):
            c2_layout.addWidget(cb)

        root.addWidget(card2)

        # Footer buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("保存配置")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        root.addLayout(btn_row)

    def _with_file_browse(self, edit: QLineEdit, file_filter: str) -> QWidget:
        wrapper = QWidget()
        h = QHBoxLayout(wrapper)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        btn = QPushButton("浏览...")
        btn.setFixedWidth(68)
        btn.clicked.connect(lambda: self._browse_file(edit, file_filter))
        h.addWidget(edit, 1)
        h.addWidget(btn)
        return wrapper

    def _browse_file(self, edit: QLineEdit, file_filter: str) -> None:
        current = edit.text().strip()
        start_dir = str(Path(current).parent) if current else ""
        chosen, _ = QFileDialog.getOpenFileName(self, "选择文件", start_dir, file_filter)
        if chosen:
            edit.setText(chosen.replace("/", "\\"))

    def _on_save(self) -> None:
        self._config.gemlatch_exe = self._exe_edit.text().strip()
        self._config.allowlist_path = self._allowlist_edit.text().strip()
        self._config.key_file_path = self._key_edit.text().strip()
        self._config.public_domain = self._domain_edit.text().strip()
        self._config.port = int(self._port_spin.value())
        self._config.theme_mode = str(self._theme_combo.currentData())
        self._config.minimize_to_tray_on_close = self._tray_close_cb.isChecked()
        self._config.enable_read_image = self._cb_read_image.isChecked()
        self._config.enable_shell_exec = self._cb_shell.isChecked()
        self._config.enable_delegate = self._cb_delegate.isChecked()
        self._config.unrestricted_fs = self._cb_unrestricted.isChecked()
        self._config.allow_broad_read_root = self._cb_broad_ro.isChecked()
        self.accept()

    def updated_config(self) -> AppConfig:
        return self._config
