"""Background health probing for local GemLatch gateway and public HTTPS tunnel."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
import threading
import time
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, Signal

from launcher.config_store import normalize_domain, normalize_path
from launcher.gateway_manager import (
    find_listening_pid,
    parse_read_roots_from_workspace_json,
    query_workspace_state,
)
from launcher.models import AppConfig, GatewayHealth, TunnelHealth


# Localhost opener bypassing system HTTP proxies (critical when Clash/v2ray is active)
_LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def query_windows_service_state(service_name: str = "Cloudflared") -> str:
    """Query a Windows service status without spawning subprocesses."""
    if os.name != "nt":
        return ""
    SC_MANAGER_CONNECT = 0x0001
    SERVICE_QUERY_STATUS = 0x0004
    STATE_MAP = {
        1: "Stopped",
        2: "StartPending",
        3: "StopPending",
        4: "Running",
        5: "ContinuePending",
        6: "PausePending",
        7: "Paused",
    }

    class SERVICE_STATUS(ctypes.Structure):
        _fields_ = [
            ("dwServiceType", wintypes.DWORD),
            ("dwCurrentState", wintypes.DWORD),
            ("dwControlsAccepted", wintypes.DWORD),
            ("dwWin32ExitCode", wintypes.DWORD),
            ("dwServiceSpecificExitCode", wintypes.DWORD),
            ("dwCheckPoint", wintypes.DWORD),
            ("dwWaitHint", wintypes.DWORD),
        ]

    try:
        advapi32 = ctypes.windll.advapi32
        advapi32.OpenSCManagerW.restype = wintypes.HANDLE
        advapi32.OpenSCManagerW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
        ]
        advapi32.OpenServiceW.restype = wintypes.HANDLE
        advapi32.OpenServiceW.argtypes = [
            wintypes.HANDLE,
            wintypes.LPCWSTR,
            wintypes.DWORD,
        ]

        scm = advapi32.OpenSCManagerW(None, None, SC_MANAGER_CONNECT)
        if not scm:
            return ""
        try:
            svc = advapi32.OpenServiceW(scm, service_name, SERVICE_QUERY_STATUS)
            if not svc:
                return ""
            try:
                status = SERVICE_STATUS()
                if advapi32.QueryServiceStatus(svc, ctypes.byref(status)):
                    return STATE_MAP.get(int(status.dwCurrentState), "")
            finally:
                advapi32.CloseServiceHandle(svc)
        finally:
            advapi32.CloseServiceHandle(scm)
    except Exception:
        return ""
    return ""


def probe_local_gateway(
    host: str,
    port: int,
    managed_pid: int | None,
) -> GatewayHealth:
    """Probe http://{host}:{port}/health directly without proxy."""
    url = f"http://{host}:{port}/health"
    req = urllib.request.Request(url, method="GET")
    try:
        with _LOCAL_OPENER.open(req, timeout=1.5) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            pid, _ = find_listening_pid(port)
            is_managed = managed_pid is not None and (pid == managed_pid or pid is None)
            return GatewayHealth(
                running=True,
                managed_by_launcher=is_managed,
                version=str(data.get("version", "")),
                tools=int(data.get("tools", 0)),
                fs_mode=str(data.get("fs_mode", "sandbox")),
                root=normalize_path(str(data.get("root", ""))),
                extra_read_roots_count=int(data.get("extra_read_roots_count", 0)),
                shell_exec=bool(data.get("shell_exec", False)),
                delegate=bool(data.get("delegate", False)),
                read_image=bool(data.get("read_image", False)),
                unrestricted_fs=bool(data.get("unrestricted_fs", False)),
                in_flight_calls=int(data.get("in_flight_calls", 0)),
                pid=pid or managed_pid,
            )
    except urllib.error.HTTPError as exc:
        return GatewayHealth(running=False, error=f"HTTP {exc.code}")
    except Exception:
        return GatewayHealth(running=False)


def probe_public_tunnel(domain: str, local_running: bool) -> TunnelHealth:
    """Probe public Cloudflare Tunnel endpoint without sending secret keys.

    GemLatch returns HTTP 403 on `/health` whenever reached via a reverse proxy
    or tunnel (loopback-only control plane guard), which cleanly proves end-to-end
    reachability from public HTTPS -> Cloudflare Tunnel -> local gemlatch.exe.
    """
    base = normalize_domain(domain)
    svc_state = query_windows_service_state("Cloudflared")
    if not base:
        return TunnelHealth(
            state="offline",
            cloudflared_service=svc_state,
            detail="未配置公网域名",
        )

    probe_url = f"{base}/health"
    req = urllib.request.Request(
        probe_url,
        method="GET",
        headers={"User-Agent": "GemLatch-Launcher/1.0"},
    )
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            ms = int((time.monotonic() - t0) * 1000)
            return TunnelHealth(
                state="online",
                http_status=resp.status,
                cloudflared_service=svc_state,
                detail=f"隧道在线 ({ms} ms)",
                latency_ms=ms,
            )
    except urllib.error.HTTPError as exc:
        ms = int((time.monotonic() - t0) * 1000)
        code = int(exc.code)
        # 403 is GemLatch's intentional loopback guard on /health -> confirms end-to-end reachability!
        # 404 also indicates GemLatch answered through the tunnel.
        if code in (403, 404, 405):
            return TunnelHealth(
                state="online",
                http_status=code,
                cloudflared_service=svc_state,
                detail=f"端到端在线 ({ms} ms)",
                latency_ms=ms,
            )
        if code in (502, 503, 521, 522, 530):
            if not local_running:
                return TunnelHealth(
                    state="standby",
                    http_status=code,
                    cloudflared_service=svc_state,
                    detail="隧道已就绪，等待本地网关启动",
                    latency_ms=ms,
                )
            return TunnelHealth(
                state="standby",
                http_status=code,
                cloudflared_service=svc_state,
                detail=f"隧道转发异常 (HTTP {code})",
                latency_ms=ms,
            )
        return TunnelHealth(
            state="offline",
            http_status=code,
            cloudflared_service=svc_state,
            detail=f"公网返回 HTTP {code}",
            latency_ms=ms,
        )
    except Exception:
        if svc_state == "Running" and not local_running:
            return TunnelHealth(
                state="standby",
                cloudflared_service=svc_state,
                detail="Cloudflared 服务运行中（公网探测超时）",
            )
        return TunnelHealth(
            state="offline",
            cloudflared_service=svc_state,
            detail="公网不可达 / 探测超时",
        )


class HealthMonitor(QObject):
    """Periodically checks local gateway and public tunnel in a background thread."""

    health_updated = Signal(object, object)  # (GatewayHealth, TunnelHealth)

    def __init__(
        self,
        get_config: callable,
        get_managed_pid: callable,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._get_config = get_config
        self._get_managed_pid = get_managed_pid
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._force_public = True
        self._cached_ro_key: tuple | None = None
        self._cached_ro_list: list[str] = []
        self._last_tunnel = TunnelHealth()
        self._last_public_ts = 0.0

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name="gemlatch-health"
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def trigger_refresh(self, include_public: bool = True) -> None:
        if include_public:
            self._force_public = True
        self._cached_ro_key = None
        self._wake_event.set()

    def _loop(self) -> None:
        prev_running: bool | None = None
        while not self._stop_event.is_set():
            cfg: AppConfig = self._get_config()
            managed_pid = self._get_managed_pid()

            gw = probe_local_gateway(cfg.host, cfg.port, managed_pid)
            if gw.running:
                ro_cache_key = (gw.pid, gw.root, gw.extra_read_roots_count)
                if ro_cache_key != self._cached_ro_key:
                    ws_data = query_workspace_state(cfg.gemlatch_exe, cfg.port)
                    if ws_data is not None:
                        self._cached_ro_list = parse_read_roots_from_workspace_json(
                            ws_data
                        )
                        self._cached_ro_key = ro_cache_key
                        gw.read_roots = list(self._cached_ro_list)
                        gw.read_roots_known = True
                    else:
                        gw.read_roots = []
                        gw.read_roots_known = False
                else:
                    gw.read_roots = list(self._cached_ro_list)
                    gw.read_roots_known = True
            else:
                self._cached_ro_key = None
                self._cached_ro_list = []

            now = time.monotonic()
            state_flipped = prev_running is not None and prev_running != gw.running
            prev_running = gw.running

            if self._force_public or state_flipped or (now - self._last_public_ts >= 8.0):
                self._force_public = False
                self._last_public_ts = now
                self._last_tunnel = probe_public_tunnel(cfg.public_domain, gw.running)

            if not self._stop_event.is_set():
                self.health_updated.emit(gw, self._last_tunnel)

            self._wake_event.wait(timeout=2.0)
            self._wake_event.clear()
