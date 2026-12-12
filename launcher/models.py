"""Core data models for GemLatch Launcher."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


DEFAULT_GEMLATCH_EXE = ""
DEFAULT_ALLOWLIST_PATH = ""
DEFAULT_KEY_FILE_PATH = ""
DEFAULT_PUBLIC_DOMAIN = ""
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 3006


@dataclass
class WorkspaceItem:
    """Represents a managed project directory."""

    path: str
    read_only: bool = False
    name: str = ""

    def display_name(self) -> str:
        if self.name.strip():
            return self.name.strip()
        p = Path(self.path)
        return p.name if p.name else self.path

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "read_only": bool(self.read_only),
            "name": self.name,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "WorkspaceItem":
        return cls(
            path=str(raw.get("path", "")).strip(),
            read_only=bool(raw.get("read_only", False)),
            name=str(raw.get("name", "")).strip(),
        )


def default_workspaces() -> list[WorkspaceItem]:
    return []


@dataclass
class AppConfig:
    """Persistent launcher configuration stored in config.json."""

    gemlatch_exe: str = DEFAULT_GEMLATCH_EXE
    allowlist_path: str = DEFAULT_ALLOWLIST_PATH
    key_file_path: str = DEFAULT_KEY_FILE_PATH
    public_domain: str = DEFAULT_PUBLIC_DOMAIN
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    primary_workspace: str = ""
    workspaces: list[WorkspaceItem] = field(default_factory=default_workspaces)
    enable_read_image: bool = False
    enable_shell_exec: bool = False
    enable_delegate: bool = False
    unrestricted_fs: bool = False
    allow_broad_read_root: bool = False
    theme_mode: str = "system"  # "system" | "light" | "dark"
    console_expanded: bool = False
    minimize_to_tray_on_close: bool = True

    def to_dict(self) -> dict:
        return {
            "gemlatch_exe": self.gemlatch_exe,
            "allowlist_path": self.allowlist_path,
            "key_file_path": self.key_file_path,
            "public_domain": self.public_domain,
            "host": self.host,
            "port": int(self.port),
            "primary_workspace": self.primary_workspace,
            "workspaces": [w.to_dict() for w in self.workspaces],
            "enable_read_image": bool(self.enable_read_image),
            "enable_shell_exec": bool(self.enable_shell_exec),
            "enable_delegate": bool(self.enable_delegate),
            "unrestricted_fs": bool(self.unrestricted_fs),
            "allow_broad_read_root": bool(self.allow_broad_read_root),
            "theme_mode": self.theme_mode,
            "console_expanded": bool(self.console_expanded),
            "minimize_to_tray_on_close": bool(self.minimize_to_tray_on_close),
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "AppConfig":
        ws_raw = raw.get("workspaces")
        if isinstance(ws_raw, list):
            workspaces = [
                WorkspaceItem.from_dict(item)
                for item in ws_raw
                if isinstance(item, dict) and str(item.get("path", "")).strip()
            ]
        else:
            workspaces = default_workspaces()

        theme = str(raw.get("theme_mode", "system")).strip().lower()
        if theme not in ("system", "light", "dark"):
            theme = "system"

        try:
            port = int(raw.get("port", DEFAULT_PORT))
            if not (1 <= port <= 65535):
                port = DEFAULT_PORT
        except (TypeError, ValueError):
            port = DEFAULT_PORT

        primary = str(raw.get("primary_workspace", "")).strip()
        if not primary and workspaces:
            primary = workspaces[0].path

        return cls(
            gemlatch_exe=str(raw.get("gemlatch_exe", DEFAULT_GEMLATCH_EXE)).strip(),
            allowlist_path=str(raw.get("allowlist_path", DEFAULT_ALLOWLIST_PATH)).strip(),
            key_file_path=str(raw.get("key_file_path", DEFAULT_KEY_FILE_PATH)).strip(),
            public_domain=str(raw.get("public_domain", DEFAULT_PUBLIC_DOMAIN)).strip(),
            host=str(raw.get("host", DEFAULT_HOST)).strip() or DEFAULT_HOST,
            port=port,
            primary_workspace=primary,
            workspaces=workspaces,
            enable_read_image=bool(raw.get("enable_read_image", False)),
            enable_shell_exec=bool(raw.get("enable_shell_exec", False)),
            enable_delegate=bool(raw.get("enable_delegate", False)),
            unrestricted_fs=bool(raw.get("unrestricted_fs", False)),
            allow_broad_read_root=bool(raw.get("allow_broad_read_root", False)),
            theme_mode=theme,
            console_expanded=bool(raw.get("console_expanded", False)),
            minimize_to_tray_on_close=bool(raw.get("minimize_to_tray_on_close", True)),
        )


@dataclass
class GatewayHealth:
    """Live telemetry from local gemlatch /health and workspace get."""

    running: bool = False
    managed_by_launcher: bool = False
    version: str = ""
    tools: int = 0
    fs_mode: str = "sandbox"
    root: str = ""
    read_roots: list[str] = field(default_factory=list)
    read_roots_known: bool = False
    extra_read_roots_count: int = 0
    shell_exec: bool = False
    delegate: bool = False
    read_image: bool = False
    unrestricted_fs: bool = False
    in_flight_calls: int = 0
    pid: int | None = None
    error: str = ""


@dataclass
class TunnelHealth:
    """Live connectivity state of the public Cloudflare Tunnel endpoint."""

    state: str = "checking"  # "online" | "standby" | "offline" | "checking"
    http_status: int | None = None
    cloudflared_service: str = ""
    detail: str = "正在检测..."
    latency_ms: int | None = None
