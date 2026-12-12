"""Configuration persistence, path normalization, and secret key helpers."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from launcher.models import AppConfig, WorkspaceItem

_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")


def get_app_dir() -> Path:
    """Return directory next to frozen .exe or repository root in dev mode."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def normalize_path(path: str) -> str:
    """Normalize a Windows directory path without resolving symlinks aggressively."""
    cleaned = path.strip().strip('"').strip("'")
    if not cleaned:
        return ""
    cleaned = cleaned.replace("/", "\\")
    # Preserve drive root like "E:\\", strip trailing slashes elsewhere
    while len(cleaned) > 3 and cleaned.endswith("\\"):
        cleaned = cleaned[:-1]
    if len(cleaned) == 2 and cleaned[1] == ":":
        cleaned += "\\"
    return cleaned


def same_path(a: str, b: str) -> bool:
    """Case-insensitive path comparison on Windows."""
    na = normalize_path(a)
    nb = normalize_path(b)
    if not na or not nb:
        return False
    return os.path.normcase(na) == os.path.normcase(nb)


def normalize_domain(domain: str) -> str:
    """Ensure https:// prefix and strip trailing slash."""
    cleaned = domain.strip().rstrip("/")
    if not cleaned:
        return ""
    if not cleaned.startswith(("https://", "http://")):
        cleaned = f"https://{cleaned}"
    return cleaned


def mask_secret_key(key: str) -> str:
    """Return a masked representation of the secret key for display."""
    k = key.strip()
    if not k:
        return ""
    if len(k) <= 10:
        return "•" * len(k)
    return f"{k[:6]}{'•' * 12}{k[-4:]}"


def build_mcp_url(domain: str, key: str, masked: bool = False) -> str:
    """Compose the full or masked Streamable HTTP MCP URL."""
    base = normalize_domain(domain)
    k = key.strip()
    if not base or not k:
        return ""
    token = mask_secret_key(k) if masked else k
    return f"{base}/mcp/{token}"


def read_secret_key(key_file_path: str) -> tuple[str | None, str]:
    """Read and validate GemLatch secret.key."""
    p = Path(normalize_path(key_file_path))
    if not p.is_file():
        return None, f"未找到密钥文件: {p}"
    try:
        raw = p.read_text(encoding="utf-8").strip()
    except OSError as exc:
        return None, f"读取密钥失败: {exc}"
    if not raw:
        return None, "密钥文件内容为空"
    if not _KEY_RE.match(raw):
        return raw, "密钥格式非标准 43 位 base64url，但仍已读取"
    return raw, ""


def active_read_roots(config: AppConfig) -> list[str]:
    """Return normalized extra mounted workspace paths (excluding primary --root)."""
    roots: list[str] = []
    seen: set[str] = set()
    primary = normalize_path(config.primary_workspace)
    primary_key = os.path.normcase(primary) if primary else ""

    for item in config.workspaces:
        if not item.read_only:
            continue
        np = normalize_path(item.path)
        if not np:
            continue
        key = os.path.normcase(np)
        if key == primary_key or key in seen:
            continue
        seen.add(key)
        roots.append(np)
    return roots


def effective_unrestricted_fs(config: AppConfig) -> bool:
    """Enable cross-directory read/write automatically whenever any extra folder is checked."""
    return bool(config.unrestricted_fs) or len(active_read_roots(config)) > 0


def detect_portable_gemlatch(base_dir: Path) -> tuple[str, str, str] | None:
    """Detect bundled gemlatch.exe alongside the launcher (./gemlatch/ or ./)."""
    candidates = (
        base_dir / "gemlatch" / "gemlatch.exe",
        base_dir / "gemlatch.exe",
    )
    for exe in candidates:
        if exe.is_file():
            folder = exe.parent
            return (
                normalize_path(str(exe)),
                normalize_path(str(folder / "allowlist.toml")),
                normalize_path(str(folder / "secret.key")),
            )
    return None


def create_initial_config(app_dir: Path) -> AppConfig:
    """Create a clean, portable initial configuration for any Windows machine."""
    bundled = detect_portable_gemlatch(app_dir)
    if bundled is not None:
        exe, allowlist, key_file = bundled
    else:
        fallback_dir = app_dir / "gemlatch"
        exe = normalize_path(str(fallback_dir / "gemlatch.exe"))
        allowlist = normalize_path(str(fallback_dir / "allowlist.toml"))
        key_file = normalize_path(str(fallback_dir / "secret.key"))

    return AppConfig(
        gemlatch_exe=exe,
        allowlist_path=allowlist,
        key_file_path=key_file,
        public_domain="",
        primary_workspace="",
        workspaces=[],
    )


class ConfigStore:
    """Reads and writes config.json atomically alongside the launcher."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (get_app_dir() / "config.json")

    def load(self) -> AppConfig:
        app_dir = self.path.parent
        if not self.path.is_file():
            cfg = create_initial_config(app_dir)
            self._normalize_config(cfg)
            self.save(cfg)
            return cfg
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("config.json root must be an object")
            cfg = AppConfig.from_dict(data)
        except (OSError, ValueError, json.JSONDecodeError):
            cfg = create_initial_config(app_dir)

        self._normalize_config(cfg)

        # Self-heal if the portable folder was moved to a different path/drive
        if cfg.gemlatch_exe and not Path(cfg.gemlatch_exe).is_file():
            bundled = detect_portable_gemlatch(app_dir)
            if bundled is not None:
                cfg.gemlatch_exe, cfg.allowlist_path, cfg.key_file_path = bundled
                self.save(cfg)

        return cfg

    def save(self, config: AppConfig) -> None:
        self._normalize_config(config)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        payload = json.dumps(config.to_dict(), ensure_ascii=False, indent=2) + "\n"
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, self.path)

    @staticmethod
    def _normalize_config(config: AppConfig) -> None:
        config.gemlatch_exe = normalize_path(config.gemlatch_exe)
        config.allowlist_path = normalize_path(config.allowlist_path)
        config.key_file_path = normalize_path(config.key_file_path)
        config.public_domain = normalize_domain(config.public_domain)
        config.primary_workspace = normalize_path(config.primary_workspace)

        deduped: list[WorkspaceItem] = []
        seen: set[str] = set()
        for ws in config.workspaces:
            np = normalize_path(ws.path)
            if not np:
                continue
            k = os.path.normcase(np)
            if k in seen:
                continue
            seen.add(k)
            ws.path = np
            deduped.append(ws)

        # Ensure primary workspace exists in the list if non-empty
        if config.primary_workspace:
            pk = os.path.normcase(config.primary_workspace)
            if pk not in seen:
                deduped.insert(
                    0, WorkspaceItem(path=config.primary_workspace, read_only=False)
                )
        elif deduped:
            config.primary_workspace = deduped[0].path

        config.workspaces = deduped
