"""Entry point for GemLatch MCP Desktop Launcher."""

from __future__ import annotations

import ctypes
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from launcher import APP_NAME
from launcher.ui.icons import create_app_icon
from launcher.ui.main_window import MainWindow

_IPC_SERVER_NAME = "GemLatchMCPLauncher_SingleInstance_v1"


def _set_windows_app_id() -> None:
    """Assign an explicit Windows AppUserModelID for clean taskbar icon & pinning."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "GemLatch.MCP.DesktopLauncher.1"
        )
    except Exception:
        pass


def _wake_existing_instance() -> bool:
    """If another instance is already running, ask it to show its window."""
    sock = QLocalSocket()
    sock.connectToServer(_IPC_SERVER_NAME)
    if sock.waitForConnected(250):
        sock.write(b"SHOW\n")
        sock.flush()
        sock.waitForBytesWritten(250)
        sock.disconnectFromServer()
        return True
    return False


def main() -> int:
    _set_windows_app_id()

    # Crisp HiDPI scaling on Windows 10/11 (125%, 150%, 175%, 200%)
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(create_app_icon("idle"))

    if _wake_existing_instance():
        return 0

    QLocalServer.removeServer(_IPC_SERVER_NAME)
    ipc_server = QLocalServer(app)
    ipc_server.listen(_IPC_SERVER_NAME)

    window = MainWindow(app)

    def _on_new_connection() -> None:
        conn = ipc_server.nextPendingConnection()
        if conn is None:
            return
        conn.waitForReadyRead(200)
        conn.readAll()
        conn.disconnectFromServer()
        window.bring_to_front()

    ipc_server.newConnection.connect(_on_new_connection)
    app.aboutToQuit.connect(window._cleanup_before_exit)

    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
