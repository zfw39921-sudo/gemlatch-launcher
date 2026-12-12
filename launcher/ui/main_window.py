"""Main WebCodex-style window and native Windows system tray controller."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from launcher import APP_NAME, APP_VERSION
from launcher.config_store import (
    ConfigStore,
    active_read_roots,
    normalize_path,
    read_secret_key,
    same_path,
)
from launcher.gateway_manager import GatewayManager, config_requires_restart
from launcher.health_monitor import HealthMonitor
from launcher.models import AppConfig, GatewayHealth, TunnelHealth, WorkspaceItem
from launcher.ui.icons import create_app_icon, create_badge_pixmap
from launcher.ui.settings_dialog import SettingsDialog
from launcher.ui.theme import (
    ThemePalette,
    apply_windows_titlebar_theme,
    build_qt_palette,
    build_stylesheet,
    resolve_theme,
)
from launcher.ui.widgets import (
    CollapsibleConsole,
    McpUrlBar,
    StatusPill,
    WorkspaceRowWidget,
)


class MainWindow(QMainWindow):
    """WebCodex-inspired desktop shell for GemLatch MCP Gateway."""

    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self._app = app
        self._store = ConfigStore()
        self._config: AppConfig = self._store.load()
        self._theme: ThemePalette = resolve_theme(self._config.theme_mode, self._app)
        self._gateway_health = GatewayHealth()
        self._tunnel_health = TunnelHealth()
        self._busy = False
        self._tray_notified = False
        self._force_quit = False

        self.setWindowTitle(f"{APP_NAME}  ·  MCP 网关控制台")
        self.setWindowIcon(create_app_icon("idle"))
        self.resize(920, 790)
        self.setMinimumSize(780, 640)

        self._manager = GatewayManager(self)
        self._monitor = HealthMonitor(
            get_config=lambda: self._config,
            get_managed_pid=lambda: self._manager.managed_pid,
            parent=self,
        )

        self._build_ui()
        self._setup_tray()
        self._connect_signals()
        self._apply_theme()
        self._refresh_credentials()
        self._rebuild_workspace_list()
        self._update_status_views()

        # Listen to Windows light/dark scheme switches live
        try:
            self._app.styleHints().colorSchemeChanged.connect(
                lambda _scheme: self._on_system_theme_changed()
            )
        except Exception:
            pass

        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._clear_toast)

        self._console.append_log(
            "info",
            f"{APP_NAME} v{APP_VERSION} 已就绪（配置文件：{self._store.path}）",
        )
        self._monitor.start()

    # ------------------------------------------------------------------ UI setup

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(12)

        # ---- Top Bar ----
        top_bar = QHBoxLayout()
        top_bar.setSpacing(10)

        logo_lbl = QLabel()
        logo_lbl.setPixmap(create_badge_pixmap(32))
        logo_lbl.setFixedSize(32, 32)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(1)
        title_lbl = QLabel(APP_NAME)
        title_lbl.setObjectName("AppTitle")
        subtitle_lbl = QLabel("零命令行管理本地 GemLatch MCP 网关与多目录读写工作区")
        subtitle_lbl.setObjectName("AppSubtitle")
        title_col.addWidget(title_lbl)
        title_col.addWidget(subtitle_lbl)

        self._theme_btn = QPushButton("主题")
        self._theme_btn.setObjectName("GhostButton")
        self._theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme_btn.setToolTip("快速切换 跟随系统 / 浅色 / 深色 外观")
        self._theme_btn.clicked.connect(self._cycle_theme)

        self._refresh_btn = QPushButton("刷新状态")
        self._refresh_btn.setObjectName("GhostButton")
        self._refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_btn.clicked.connect(self._manual_refresh)

        self._settings_btn = QPushButton("配置")
        self._settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._settings_btn.clicked.connect(self._open_settings)

        top_bar.addWidget(logo_lbl)
        top_bar.addLayout(title_col)
        top_bar.addStretch(1)
        top_bar.addWidget(self._theme_btn)
        top_bar.addWidget(self._refresh_btn)
        top_bar.addWidget(self._settings_btn)
        root.addLayout(top_bar)

        # ---- Card 1: Connections & Status Overview ----
        conn_card = QFrame()
        conn_card.setObjectName("Card")
        conn_layout = QVBoxLayout(conn_card)
        conn_layout.setContentsMargins(16, 14, 16, 14)
        conn_layout.setSpacing(11)

        conn_top = QHBoxLayout()
        conn_top.setSpacing(8)

        self._local_pill = StatusPill("本地网关")
        self._tunnel_pill = StatusPill("公网隧道")

        self._start_btn = QPushButton("启动服务")
        self._start_btn.setObjectName("PrimaryButton")
        self._start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._start_btn.clicked.connect(self._on_start_clicked)

        self._stop_btn = QPushButton("停止服务")
        self._stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._stop_btn.clicked.connect(self._on_stop_clicked)

        self._restart_btn = QPushButton("重启服务")
        self._restart_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._restart_btn.clicked.connect(self._on_restart_clicked)

        conn_top.addWidget(self._local_pill)
        conn_top.addWidget(self._tunnel_pill)
        conn_top.addStretch(1)
        conn_top.addWidget(self._start_btn)
        conn_top.addWidget(self._restart_btn)
        conn_top.addWidget(self._stop_btn)
        conn_layout.addLayout(conn_top)

        self._meta_lbl = QLabel("正在探测本地 127.0.0.1:3006 与公网隧道状态...")
        self._meta_lbl.setObjectName("MutedText")
        self._meta_lbl.setWordWrap(True)
        conn_layout.addWidget(self._meta_lbl)

        self._url_bar = McpUrlBar()
        self._url_bar.copied.connect(self._show_toast)
        conn_layout.addWidget(self._url_bar)

        root.addWidget(conn_card)

        # ---- Card 2: Projects / Workspaces ----
        proj_card = QFrame()
        proj_card.setObjectName("Card")
        proj_layout = QVBoxLayout(proj_card)
        proj_layout.setContentsMargins(16, 14, 16, 14)
        proj_layout.setSpacing(10)

        proj_header = QHBoxLayout()
        proj_header.setSpacing(8)

        proj_title_col = QVBoxLayout()
        proj_title_col.setContentsMargins(0, 0, 0, 0)
        proj_title_col.setSpacing(2)
        self._proj_title = QLabel("工作区管理 (Projects)")
        self._proj_title.setObjectName("SectionTitle")
        proj_hint = QLabel("点击「设为主工作区」支持运行中毫秒热切；勾选「协同读写」即同时授予其他目录完整读写权限")
        proj_hint.setObjectName("SectionHint")
        proj_title_col.addWidget(self._proj_title)
        proj_title_col.addWidget(proj_hint)

        self._add_ws_btn = QPushButton("+ 添加文件夹")
        self._add_ws_btn.setObjectName("PrimaryButton")
        self._add_ws_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_ws_btn.clicked.connect(self._on_add_workspace)

        proj_header.addLayout(proj_title_col, 1)
        proj_header.addWidget(self._add_ws_btn)
        proj_layout.addLayout(proj_header)

        # Pending restart / external mismatch banner (hidden unless needed)
        self._sync_banner = QFrame()
        self._sync_banner.setObjectName("BannerInfo")
        banner_h = QHBoxLayout(self._sync_banner)
        banner_h.setContentsMargins(12, 7, 10, 7)
        banner_h.setSpacing(10)
        self._sync_banner_lbl = QLabel()
        self._sync_banner_lbl.setObjectName("BannerText")
        self._sync_apply_btn = QPushButton("立即应用并重启")
        self._sync_apply_btn.setObjectName("WarnButton")
        self._sync_apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sync_apply_btn.clicked.connect(self._on_restart_clicked)
        banner_h.addWidget(self._sync_banner_lbl, 1)
        banner_h.addWidget(self._sync_apply_btn)
        self._sync_banner.setVisible(False)
        proj_layout.addWidget(self._sync_banner)

        # Scrollable workspace cards
        self._ws_scroll = QScrollArea()
        self._ws_scroll.setWidgetResizable(True)
        self._ws_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._ws_scroll.setMinimumHeight(230)
        self._ws_scroll.viewport().setObjectName("TransparentScrollContainer")
        self._ws_container = QWidget()
        self._ws_container.setObjectName("TransparentScrollContainer")
        self._ws_list_layout = QVBoxLayout(self._ws_container)
        self._ws_list_layout.setContentsMargins(0, 2, 4, 2)
        self._ws_list_layout.setSpacing(8)
        self._ws_list_layout.addStretch(1)
        self._ws_scroll.setWidget(self._ws_container)
        proj_layout.addWidget(self._ws_scroll, 1)

        root.addWidget(proj_card, 1)

        # ---- Card 3: Collapsible Runtime Console ----
        self._console = CollapsibleConsole(expanded=self._config.console_expanded)
        self._console.toggled.connect(self._on_console_toggled)
        self._console.copied.connect(self._show_toast)
        root.addWidget(self._console)

        # ---- Subtle bottom toast bar ----
        footer = QHBoxLayout()
        footer.setContentsMargins(2, 0, 2, 0)
        self._toast_lbl = QLabel("")
        self._toast_lbl.setObjectName("ToastBar")
        self._footer_hint = QLabel("关闭窗口将自动最小化至系统托盘")
        self._footer_hint.setObjectName("SectionHint")
        footer.addWidget(self._toast_lbl, 1)
        footer.addWidget(self._footer_hint)
        root.addLayout(footer)

    # -------------------------------------------------------------- System Tray

    def _setup_tray(self) -> None:
        self._tray: QSystemTrayIcon | None = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return

        self._tray = QSystemTrayIcon(create_app_icon("stopped"), self)
        self._tray.setToolTip(f"{APP_NAME} · 正在检测状态")
        self._tray_menu = QMenu()
        self._tray.setContextMenu(self._tray_menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._rebuild_tray_menu()
        self._tray.show()

    def _rebuild_tray_menu(self) -> None:
        if not self._tray:
            return
        self._tray_menu.clear()

        gw = self._gateway_health
        status_text = (
            f"运行中 · 端口 {self._config.port} ({gw.tools} 工具)"
            if gw.running
            else f"已停止 · 端口 {self._config.port}"
        )
        hdr = QAction(status_text, self)
        hdr.setEnabled(False)
        self._tray_menu.addAction(hdr)
        self._tray_menu.addSeparator()

        show_act = QAction("显示主窗口", self)
        show_act.triggered.connect(self.bring_to_front)
        self._tray_menu.addAction(show_act)

        copy_act = QAction("复制完整 MCP 地址", self)
        copy_act.triggered.connect(self._copy_url_from_tray)
        self._tray_menu.addAction(copy_act)

        self._tray_menu.addSeparator()

        ws_menu = QMenu("快速切换主工作区", self._tray_menu)
        for ws in self._config.workspaces:
            act = QAction(ws.display_name(), ws_menu)
            act.setCheckable(True)
            act.setChecked(same_path(ws.path, self._config.primary_workspace))
            act.setToolTip(ws.path)
            path_copy = ws.path
            act.triggered.connect(
                lambda _checked=False, p=path_copy: self._on_select_primary(p)
            )
            ws_menu.addAction(act)
        self._tray_menu.addMenu(ws_menu)

        self._tray_menu.addSeparator()

        if gw.running:
            restart_act = QAction("重启服务", self)
            restart_act.triggered.connect(self._on_restart_clicked)
            self._tray_menu.addAction(restart_act)

            stop_act = QAction("停止服务", self)
            stop_act.triggered.connect(self._on_stop_clicked)
            self._tray_menu.addAction(stop_act)
        else:
            start_act = QAction("启动服务", self)
            start_act.triggered.connect(self._on_start_clicked)
            self._tray_menu.addAction(start_act)

        self._tray_menu.addSeparator()

        quit_act = QAction("彻底退出", self)
        quit_act.triggered.connect(self.quit_completely)
        self._tray_menu.addAction(quit_act)

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.bring_to_front()

    def _copy_url_from_tray(self) -> None:
        ok = self._url_bar.copy_full_url()
        if self._tray:
            self._tray.showMessage(
                APP_NAME,
                "完整 MCP 地址已复制到剪贴板。" if ok else "尚未读取到有效的 secret.key。",
                QSystemTrayIcon.MessageIcon.Information,
                2000,
            )

    def bring_to_front(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    # --------------------------------------------------------------- Connections

    def _connect_signals(self) -> None:
        self._manager.log_received.connect(self._console.append_log)
        self._manager.operation_started.connect(self._on_op_started)
        self._manager.operation_finished.connect(self._on_op_finished)
        self._manager.process_exited.connect(
            lambda _code: self._monitor.trigger_refresh(include_public=True)
        )
        self._monitor.health_updated.connect(self._on_health_updated)

    # -------------------------------------------------------------------- Theme

    def _apply_theme(self) -> None:
        self._theme = resolve_theme(self._config.theme_mode, self._app)
        self._app.setPalette(build_qt_palette(self._theme))
        self._app.setStyleSheet(build_stylesheet(self._theme))
        apply_windows_titlebar_theme(self, self._theme.is_dark)

        mode_names = {"system": "外观：跟随系统", "light": "外观：浅色", "dark": "外观：深色"}
        self._theme_btn.setText(mode_names.get(self._config.theme_mode, "外观"))
        self._update_status_views()

    def _on_system_theme_changed(self) -> None:
        if self._config.theme_mode == "system":
            self._apply_theme()

    def _cycle_theme(self) -> None:
        order = ["system", "light", "dark"]
        idx = order.index(self._config.theme_mode) if self._config.theme_mode in order else 0
        self._config.theme_mode = order[(idx + 1) % len(order)]
        self._store.save(self._config)
        self._apply_theme()

    # ----------------------------------------------------------- State & Refresh

    def _refresh_credentials(self) -> None:
        key, err = read_secret_key(self._config.key_file_path)
        self._url_bar.update_credentials(self._config.public_domain, key, err)

    def _manual_refresh(self) -> None:
        self._refresh_credentials()
        self._monitor.trigger_refresh(include_public=True)
        self._show_toast("正在刷新本地网关与公网隧道状态...")

    def _on_health_updated(
        self, gw: GatewayHealth, tunnel: TunnelHealth
    ) -> None:
        prev_root = self._gateway_health.root
        prev_running = self._gateway_health.running
        prev_ro = tuple(self._gateway_health.read_roots)
        prev_unrestricted = self._gateway_health.unrestricted_fs

        self._gateway_health = gw
        self._tunnel_health = tunnel
        self._update_status_views()

        # Rebuild rows only when live workspace markers changed
        if (
            prev_running != gw.running
            or not same_path(prev_root, gw.root)
            or prev_ro != tuple(gw.read_roots)
            or prev_unrestricted != gw.unrestricted_fs
        ):
            self._rebuild_workspace_list()

    def _update_status_views(self) -> None:
        gw = self._gateway_health
        tun = self._tunnel_health

        # Local gateway status pill
        if self._busy:
            self._local_pill.set_status("warn", "执行中...", self._theme)
        elif gw.running:
            origin = "托管中" if gw.managed_by_launcher else "外部实例"
            ver = f"v{gw.version} · " if gw.version else ""
            self._local_pill.set_status(
                "success",
                f"运行中 ({origin})",
                self._theme,
                tooltip=(
                    f"127.0.0.1:{self._config.port}\n"
                    f"版本: {gw.version or '未知'} | PID: {gw.pid or '未知'}\n"
                    f"工具数: {gw.tools} | 文件模式: {gw.fs_mode}\n"
                    f"当前主工作区: {gw.root}"
                ),
            )
            ro_part = (
                f" · 协同读写 {gw.extra_read_roots_count} 个目录"
                if gw.extra_read_roots_count and gw.unrestricted_fs
                else (
                    f" · 挂载 {gw.extra_read_roots_count} 个只读目录"
                    if gw.extra_read_roots_count
                    else ""
                )
            )
            mode_label = "多目录读写" if gw.unrestricted_fs else "单目录沙盒"
            live_name = Path(gw.root).name if gw.root else "未知"
            self._meta_lbl.setText(
                f"本地 {self._config.host}:{self._config.port}  |  {ver}{gw.tools} 工具  |  "
                f"模式: {mode_label}  |  生效目录: {live_name}{ro_part}"
            )
        else:
            self._local_pill.set_status(
                "neutral",
                "已停止",
                self._theme,
                tooltip=f"本地端口 {self._config.host}:{self._config.port} 未监听",
            )
            ro_cnt = len(active_read_roots(self._config))
            target_name = (
                Path(self._config.primary_workspace).name
                if self._config.primary_workspace
                else "未选择"
            )
            self._meta_lbl.setText(
                f"服务已停止  |  就绪主工作区: {target_name}"
                + (f"  |  待协同读写 {ro_cnt} 个目录" if ro_cnt else "")
            )

        # Public tunnel status pill
        domain_short = self._config.public_domain.replace("https://", "").replace("http://", "")
        if tun.state == "online":
            self._tunnel_pill.set_status(
                "success",
                "在线",
                self._theme,
                tooltip=f"{domain_short}\n{tun.detail}\nCloudflared 服务: {tun.cloudflared_service or '未知'}",
            )
        elif tun.state == "standby":
            self._tunnel_pill.set_status(
                "warn",
                "待命",
                self._theme,
                tooltip=f"{domain_short}\n{tun.detail}\nCloudflared 服务: {tun.cloudflared_service or '未知'}",
            )
        elif tun.state == "checking":
            self._tunnel_pill.set_status("neutral", "检测中", self._theme)
        else:
            self._tunnel_pill.set_status(
                "neutral",
                "离线",
                self._theme,
                tooltip=f"{domain_short}\n{tun.detail}\nCloudflared 服务: {tun.cloudflared_service or '未知'}",
            )

        # Action button states
        self._start_btn.setEnabled((not self._busy) and (not gw.running))
        self._stop_btn.setEnabled((not self._busy) and gw.running)
        self._restart_btn.setEnabled((not self._busy) and gw.running)

        # Pending config sync banner
        self._update_sync_banner()

        # Footer hint
        self._footer_hint.setText(
            "关闭窗口将最小化至系统托盘"
            if self._config.minimize_to_tray_on_close
            else "关闭窗口将直接退出启动器"
        )

        # Update tray icon & menu
        if self._tray:
            tray_state = "running" if gw.running else "stopped"
            self._tray.setIcon(create_app_icon(tray_state))
            self._tray.setToolTip(
                f"{APP_NAME}\n"
                + (
                    f"运行中 · {Path(gw.root).name if gw.root else ''}"
                    if gw.running
                    else "已停止"
                )
            )
            self._rebuild_tray_menu()

    def _update_sync_banner(self) -> None:
        gw = self._gateway_health
        if not gw.running or self._busy:
            self._sync_banner.setVisible(False)
            return

        reasons: list[str] = []
        if config_requires_restart(self._config, gw):
            reasons.append("协同读写目录或权限模式与当前运行实例不一致")
        if self._config.primary_workspace and gw.root and not same_path(
            self._config.primary_workspace, gw.root
        ):
            reasons.append(
                f"当前运行实例目录为「{Path(gw.root).name}」，与预设主工作区不同"
            )

        if reasons:
            self._sync_banner_lbl.setText("提示：" + "；".join(reasons) + "。")
            self._sync_apply_btn.setText(
                "应用并接管重启" if not gw.managed_by_launcher else "立即应用并重启"
            )
            self._sync_banner.setVisible(True)
        else:
            self._sync_banner.setVisible(False)

    # ------------------------------------------------------------ Workspace UI

    def _rebuild_workspace_list(self) -> None:
        # Clear existing row widgets (keep trailing stretch)
        while self._ws_list_layout.count() > 1:
            item = self._ws_list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        gw = self._gateway_health
        self._proj_title.setText(
            f"工作区管理 (Projects · {len(self._config.workspaces)})"
        )

        if not self._config.workspaces:
            empty_lbl = QLabel(
                "尚未添加工作区文件夹。\n"
                "请点击右上角「+ 添加文件夹」选择要开放给 Gemini 访问的项目目录。"
            )
            empty_lbl.setObjectName("MutedText")
            empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_lbl.setContentsMargins(16, 42, 16, 42)
            self._ws_list_layout.insertWidget(0, empty_lbl)
            return

        for idx, ws in enumerate(self._config.workspaces):
            is_primary = same_path(ws.path, self._config.primary_workspace)
            is_live_root = gw.running and same_path(ws.path, gw.root)
            is_live_ro = gw.running and any(
                same_path(ws.path, r) for r in gw.read_roots
            )
            row = WorkspaceRowWidget(
                item=ws,
                is_primary=is_primary,
                is_live_root=is_live_root,
                is_live_read_root=is_live_ro,
                is_live_rw=gw.unrestricted_fs,
            )
            row.primary_requested.connect(self._on_select_primary)
            row.read_only_toggled.connect(self._on_toggle_read_only)
            row.open_folder_requested.connect(self._on_open_folder)
            row.remove_requested.connect(self._on_remove_workspace)
            self._ws_list_layout.insertWidget(idx, row)

    # --------------------------------------------------------------- Actions

    def _on_op_started(self, label: str) -> None:
        self._busy = True
        self._update_status_views()
        self._show_toast(f"正在{label}...")

    def _on_op_finished(self, ok: bool, summary: str) -> None:
        self._busy = False
        self._show_toast(summary)
        self._refresh_credentials()
        self._monitor.trigger_refresh(include_public=True)
        self._update_status_views()
        if not ok and not self._console.is_expanded:
            self._console.set_expanded(True)

    def _on_start_clicked(self) -> None:
        if not self._config.primary_workspace:
            QMessageBox.information(
                self,
                APP_NAME,
                "请先点击「+ 添加文件夹」选择一个主工作区目录，然后再启动服务。",
            )
            return
        self._manager.start(self._config)

    def _on_stop_clicked(self) -> None:
        self._manager.stop(self._config, stop_external=True)

    def _on_restart_clicked(self) -> None:
        self._manager.restart(self._config)

    def _on_add_workspace(self) -> None:
        start_dir = ""
        if self._config.primary_workspace and Path(self._config.primary_workspace).is_dir():
            start_dir = str(Path(self._config.primary_workspace).parent)
        chosen = QFileDialog.getExistingDirectory(
            self, "选择项目工作区文件夹", start_dir
        )
        if not chosen:
            return
        norm = normalize_path(chosen)
        if any(same_path(w.path, norm) for w in self._config.workspaces):
            self._show_toast("该文件夹已在工作区列表中")
            return
        self._config.workspaces.append(WorkspaceItem(path=norm, read_only=False))
        if not self._config.primary_workspace:
            self._config.primary_workspace = norm
        self._store.save(self._config)
        self._rebuild_workspace_list()
        self._rebuild_tray_menu()
        self._console.append_log("info", f"已添加工作区：{norm}")
        self._show_toast(f"已添加文件夹：{Path(norm).name}")

    def _on_select_primary(self, path: str) -> None:
        norm = normalize_path(path)
        self._config.primary_workspace = norm
        self._store.save(self._config)
        self._rebuild_workspace_list()
        self._update_status_views()
        self._manager.apply_primary_workspace(
            self._config, norm, self._gateway_health
        )

    def _on_toggle_read_only(self, path: str, checked: bool) -> None:
        for ws in self._config.workspaces:
            if same_path(ws.path, path):
                ws.read_only = checked
                break
        self._store.save(self._config)
        self._update_sync_banner()
        action_txt = "已勾选协同读写目录" if checked else "已取消协同读写目录"
        self._console.append_log("info", f"{action_txt}：{path}")
        if self._gateway_health.running:
            self._show_toast("协同读写目录已变更，点击上方「立即应用并重启」生效")
        else:
            self._show_toast(f"{action_txt}（启动服务后生效）")

    def _on_open_folder(self, path: str) -> None:
        norm = normalize_path(path)
        if not Path(norm).is_dir():
            self._show_toast(f"目录不存在：{norm}")
            return
        try:
            os.startfile(norm)
        except OSError as exc:
            self._show_toast(f"无法打开资源管理器：{exc}")

    def _on_remove_workspace(self, path: str) -> None:
        if len(self._config.workspaces) <= 1:
            QMessageBox.information(self, APP_NAME, "至少需要保留一个工作区目录。")
            return

        was_primary = same_path(path, self._config.primary_workspace)
        self._config.workspaces = [
            w for w in self._config.workspaces if not same_path(w.path, path)
        ]
        if was_primary and self._config.workspaces:
            self._config.primary_workspace = self._config.workspaces[0].path
        self._store.save(self._config)
        self._rebuild_workspace_list()
        self._update_status_views()
        self._console.append_log("info", f"已从列表移除工作区：{path}")
        self._show_toast(f"已移除：{Path(path).name}")

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self._config, self._theme, self)
        if dlg.exec() == SettingsDialog.DialogCode.Accepted:
            self._config = dlg.updated_config()
            self._store.save(self._config)
            self._apply_theme()
            self._refresh_credentials()
            self._monitor.trigger_refresh(include_public=True)
            self._console.append_log("info", "已保存启动器配置。")
            self._show_toast("配置已保存")

    def _on_console_toggled(self, expanded: bool) -> None:
        self._config.console_expanded = expanded
        self._store.save(self._config)

    def _show_toast(self, message: str) -> None:
        self._toast_lbl.setText(message)
        self._toast_timer.start(4500)

    def _clear_toast(self) -> None:
        self._toast_lbl.setText("")

    # --------------------------------------------------------- Window lifecycle

    def closeEvent(self, event: QCloseEvent) -> None:
        if (
            not self._force_quit
            and self._config.minimize_to_tray_on_close
            and self._tray is not None
            and self._tray.isVisible()
        ):
            event.ignore()
            self.hide()
            if not self._tray_notified:
                self._tray_notified = True
                self._tray.showMessage(
                    APP_NAME,
                    "已最小化到系统托盘，右键托盘图标可快速切换工作区或彻底退出。",
                    QSystemTrayIcon.MessageIcon.Information,
                    2500,
                )
            return

        self._cleanup_before_exit()
        event.accept()

    def quit_completely(self) -> None:
        self._force_quit = True
        self._cleanup_before_exit()
        if self._tray:
            self._tray.hide()
        self._app.quit()

    def _cleanup_before_exit(self) -> None:
        self._monitor.stop()
        self._manager.shutdown_managed()
