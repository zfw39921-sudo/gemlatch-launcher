"""Process lifecycle, Windows Job Object cleanup, and workspace hot-switching."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import threading
import time
from typing import Callable

from PySide6.QtCore import QObject, Signal

from launcher.config_store import (
    active_read_roots,
    effective_unrestricted_fs,
    normalize_path,
    read_secret_key,
    same_path,
)
from launcher.models import AppConfig, GatewayHealth

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


class _WindowsJobGuard:
    """Assigns spawned child processes to a Job Object that closes on parent exit."""

    def __init__(self) -> None:
        self._handle: int | None = None
        if os.name != "nt":
            return
        try:
            kernel32 = ctypes.windll.kernel32
            kernel32.CreateJobObjectW.restype = wintypes.HANDLE
            kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]

            handle = kernel32.CreateJobObjectW(None, None)
            if not handle:
                return

            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [(n, ctypes.c_uint64) for n in (
                    "ReadOperationCount",
                    "WriteOperationCount",
                    "OtherOperationCount",
                    "ReadTransferCount",
                    "WriteTransferCount",
                    "OtherTransferCount",
                )]

            class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
            JobObjectExtendedLimitInformation = 9

            info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE

            ok = kernel32.SetInformationJobObject(
                handle,
                JobObjectExtendedLimitInformation,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
            if ok:
                self._handle = handle
            else:
                kernel32.CloseHandle(handle)
        except Exception:
            self._handle = None

    def assign(self, pid: int) -> None:
        if not self._handle or os.name != "nt":
            return
        PROCESS_SET_QUOTA = 0x0100
        PROCESS_TERMINATE = 0x0001
        kernel32 = ctypes.windll.kernel32
        proc_handle = kernel32.OpenProcess(
            PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, pid
        )
        if not proc_handle:
            return
        try:
            kernel32.AssignProcessToJobObject(self._handle, proc_handle)
        finally:
            kernel32.CloseHandle(proc_handle)

    def close(self) -> None:
        if self._handle and os.name == "nt":
            try:
                ctypes.windll.kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None


def get_process_image_name(pid: int) -> str:
    """Return executable basename (e.g. 'gemlatch.exe') for a PID on Windows."""
    if os.name != "nt" or pid <= 0:
        return ""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return Path(buf.value).name
        return ""
    finally:
        kernel32.CloseHandle(handle)


def find_listening_pid(port: int) -> tuple[int | None, str]:
    """Find PID and process executable name listening on TCP IPv4 port."""
    if os.name != "nt":
        return None, ""
    try:
        iphlpapi = ctypes.windll.iphlpapi
        AF_INET = 2
        TCP_TABLE_OWNER_PID_LISTENER = 3
        MIB_TCP_STATE_LISTEN = 2

        size = wintypes.DWORD(0)
        iphlpapi.GetExtendedTcpTable(
            None, ctypes.byref(size), False, AF_INET, TCP_TABLE_OWNER_PID_LISTENER, 0
        )
        if size.value == 0:
            return None, ""
        buf = (ctypes.c_ubyte * size.value)()
        ret = iphlpapi.GetExtendedTcpTable(
            buf, ctypes.byref(size), False, AF_INET, TCP_TABLE_OWNER_PID_LISTENER, 0
        )
        if ret != 0:
            return None, ""

        raw = bytes(buf)
        num_entries = struct.unpack_from("<I", raw, 0)[0]
        offset = 4
        # MIB_TCPROW_OWNER_PID: 6 DWORDs = 24 bytes
        # (dwState, dwLocalAddr, dwLocalPort, dwRemoteAddr, dwRemotePort, dwOwningPid)
        for _ in range(num_entries):
            if offset + 24 > len(raw):
                break
            state, _laddr, lport_raw, _raddr, _rport, pid = struct.unpack_from(
                "<IIIIII", raw, offset
            )
            offset += 24
            # Port is stored in network byte order in the low 16 bits
            local_port = socket.ntohs(lport_raw & 0xFFFF)
            if state == MIB_TCP_STATE_LISTEN and local_port == port:
                return int(pid), get_process_image_name(int(pid))
    except Exception:
        pass
    return None, ""


def terminate_pid(pid: int) -> bool:
    """Terminate a process by PID on Windows without spawning console windows."""
    if os.name != "nt" or pid <= 0:
        return False
    PROCESS_TERMINATE = 0x0001
    SYNCHRONIZE = 0x00100000
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_TERMINATE | SYNCHRONIZE, False, pid)
    if not handle:
        return False
    try:
        ok = bool(kernel32.TerminateProcess(handle, 0))
        if ok:
            kernel32.WaitForSingleObject(handle, 3000)
        return ok
    finally:
        kernel32.CloseHandle(handle)


def build_launch_command(config: AppConfig) -> list[str]:
    """Build exact gemlatch.exe CLI arguments from AppConfig."""
    cmd = [
        normalize_path(config.gemlatch_exe),
        "--root",
        normalize_path(config.primary_workspace),
        "--host",
        config.host.strip() or "127.0.0.1",
        "--port",
        str(int(config.port)),
        "--allowlist",
        normalize_path(config.allowlist_path),
        "--key-file",
        normalize_path(config.key_file_path),
    ]
    for ro in active_read_roots(config):
        cmd.extend(["--read-root", ro])

    if config.enable_read_image:
        cmd.append("--enable-read-image")
    if config.enable_shell_exec:
        cmd.append("--enable-shell-exec")
    if config.enable_delegate:
        cmd.append("--enable-delegate")
    if effective_unrestricted_fs(config):
        cmd.append("--unrestricted-fs")
    if config.allow_broad_read_root:
        cmd.append("--allow-broad-read-root")
    return cmd


def config_requires_restart(config: AppConfig, health: GatewayHealth | None) -> bool:
    """Check whether live gateway needs a full restart (vs hot-switching --root)."""
    if not health or not health.running:
        return False

    # Compare capability flags
    if (
        bool(config.enable_shell_exec) != bool(health.shell_exec)
        or bool(config.enable_delegate) != bool(health.delegate)
        or bool(config.enable_read_image) != bool(health.read_image)
        or effective_unrestricted_fs(config) != bool(health.unrestricted_fs)
    ):
        return True

    desired_ro = active_read_roots(config)
    if health.read_roots_known:
        desired_set = {os.path.normcase(normalize_path(p)) for p in desired_ro}
        live_set = {os.path.normcase(normalize_path(p)) for p in health.read_roots}
        return desired_set != live_set

    return len(desired_ro) != int(health.extra_read_roots_count)


def query_workspace_state(gemlatch_exe: str, port: int) -> dict | None:
    """Query `gemlatch.exe workspace get --port <port>` silently."""
    exe = normalize_path(gemlatch_exe)
    if not exe or not Path(exe).is_file():
        return None
    try:
        proc = subprocess.run(
            [exe, "workspace", "get", "--port", str(int(port))],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4,
            creationflags=CREATE_NO_WINDOW,
        )
        if proc.returncode != 0:
            return None
        data = json.loads(proc.stdout)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def parse_read_roots_from_workspace_json(data: dict | None) -> list[str]:
    """Extract normalized read-only root paths from `workspace get` JSON."""
    if not isinstance(data, dict):
        return []
    raw_list = data.get("read_roots")
    if not isinstance(raw_list, list):
        return []
    out: list[str] = []
    for item in raw_list:
        if isinstance(item, dict) and item.get("root"):
            out.append(normalize_path(str(item["root"])))
        elif isinstance(item, str) and item.strip():
            out.append(normalize_path(item))
    return out


class GatewayManager(QObject):
    """Manages gemlatch.exe lifecycle, async log streaming, and hot-switching."""

    log_received = Signal(str, str)  # (level, message)
    operation_started = Signal(str)  # description
    operation_finished = Signal(bool, str)  # (ok, summary)
    process_exited = Signal(int)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._lock = threading.RLock()
        self._op_lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._managed_pid: int | None = None
        self._job = _WindowsJobGuard()
        self._stopping = False
        self._active_secret: str | None = None

    @property
    def is_managed_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    @property
    def managed_pid(self) -> int | None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return self._proc.pid
            return None

    def _emit_log(self, level: str, text: str) -> None:
        cleaned = text.rstrip("\r\n")
        if not cleaned:
            return
        # Never accidentally print secret key to the console drawer
        if self._active_secret and self._active_secret in cleaned:
            cleaned = cleaned.replace(self._active_secret, "<REDACTED_KEY>")
        self.log_received.emit(level, cleaned)

    def _run_async(self, label: str, fn: Callable[[], tuple[bool, str]]) -> None:
        def _worker() -> None:
            if not self._op_lock.acquire(blocking=False):
                self._emit_log("warn", f"已有操作正在执行，已忽略重复请求：{label}")
                return
            self.operation_started.emit(label)
            try:
                ok, msg = fn()
            except Exception as exc:
                ok, msg = False, f"{label}异常：{exc}"
                self._emit_log("error", msg)
            finally:
                self._op_lock.release()
            self.operation_finished.emit(ok, msg)

        threading.Thread(target=_worker, daemon=True, name="gemlatch-op").start()

    def _validate_before_start(self, config: AppConfig) -> str | None:
        exe = Path(normalize_path(config.gemlatch_exe))
        if not exe.is_file():
            return f"找不到 gemlatch.exe：{exe}"
        allowlist = Path(normalize_path(config.allowlist_path))
        if not allowlist.is_file():
            return f"找不到 allowlist.toml：{allowlist}"
        root = Path(normalize_path(config.primary_workspace))
        if not config.primary_workspace or not root.is_dir():
            return f"主工作区目录不存在：{config.primary_workspace}"
        for ro in active_read_roots(config):
            if not Path(ro).is_dir():
                return f"协同读写目录不存在：{ro}"
        return None

    def _stop_sync(self, port: int, stop_external: bool = True) -> tuple[bool, str]:
        with self._lock:
            proc = self._proc
            self._stopping = True

        if proc is not None and proc.poll() is None:
            pid = proc.pid
            self._emit_log("info", f"正在停止托管的 gemlatch 进程 (PID {pid})...")
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=2.0)
                except Exception:
                    pass
            except Exception as exc:
                self._emit_log("warn", f"停止子进程时出现提示：{exc}")
            with self._lock:
                self._proc = None
                self._managed_pid = None

        # Also check if an external gemlatch.exe still owns the port
        if stop_external:
            ext_pid, ext_name = find_listening_pid(port)
            if ext_pid is not None:
                if ext_name.lower() == "gemlatch.exe":
                    self._emit_log(
                        "info",
                        f"检测到外部 gemlatch.exe 正在占用端口 {port} (PID {ext_pid})，正在停止...",
                    )
                    if not terminate_pid(ext_pid):
                        return False, f"无法结束外部 gemlatch.exe (PID {ext_pid})，请检查权限"
                else:
                    return (
                        False,
                        f"端口 {port} 被非 GemLatch 程序占用：{ext_name or '未知进程'} (PID {ext_pid})",
                    )

        # Wait briefly for port release
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            pid_now, _ = find_listening_pid(port)
            if pid_now is None:
                break
            time.sleep(0.1)

        with self._lock:
            self._stopping = False
        self._emit_log("success", "GemLatch 服务已停止。")
        return True, "服务已停止"

    def _start_sync(self, config: AppConfig) -> tuple[bool, str]:
        err = self._validate_before_start(config)
        if err:
            self._emit_log("error", err)
            return False, err

        key, _ = read_secret_key(config.key_file_path)
        self._active_secret = key

        # If something already listens on target port, handle cleanly
        existing_pid, existing_name = find_listening_pid(config.port)
        if existing_pid is not None:
            if existing_name.lower() == "gemlatch.exe":
                self._emit_log(
                    "info",
                    f"端口 {config.port} 已有旧 gemlatch 实例 (PID {existing_pid})，正在无缝重启接管...",
                )
                ok_stop, msg_stop = self._stop_sync(config.port, stop_external=True)
                if not ok_stop:
                    return False, msg_stop
            else:
                msg = (
                    f"启动失败：端口 {config.port} 已被 {existing_name or '其他进程'} "
                    f"(PID {existing_pid}) 占用。"
                )
                self._emit_log("error", msg)
                return False, msg

        cmd = build_launch_command(config)
        exe_dir = str(Path(config.gemlatch_exe).parent)
        self._emit_log("info", f"正在启动网关：{subprocess.list2cmdline(cmd)}")

        try:
            proc = subprocess.Popen(
                cmd,
                cwd=exe_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=1,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
            )
        except OSError as exc:
            msg = f"无法拉起 gemlatch.exe：{exc}"
            self._emit_log("error", msg)
            return False, msg

        self._job.assign(proc.pid)
        with self._lock:
            self._proc = proc
            self._managed_pid = proc.pid
            self._stopping = False

        # Start async stdout/stderr reader threads
        threading.Thread(
            target=self._pump_stream,
            args=(proc, proc.stdout, "stdout"),
            daemon=True,
            name="gemlatch-stdout",
        ).start()
        threading.Thread(
            target=self._pump_stream,
            args=(proc, proc.stderr, "stderr"),
            daemon=True,
            name="gemlatch-stderr",
        ).start()
        threading.Thread(
            target=self._watch_exit,
            args=(proc,),
            daemon=True,
            name="gemlatch-wait",
        ).start()

        # Wait up to 4s until TCP port accepts connection or process exits early
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                code = proc.returncode
                msg = f"GemLatch 启动后意外退出（退出码 {code}），请查看下方运行日志。"
                self._emit_log("error", msg)
                return False, msg
            if self._tcp_open(config.host, config.port):
                ro_cnt = len(active_read_roots(config))
                msg = (
                    f"GemLatch 已启动 (PID {proc.pid})，"
                    f"主工作区：{Path(config.primary_workspace).name}"
                    + (f"，协同读写 {ro_cnt} 个目录" if ro_cnt else "")
                )
                self._emit_log("success", msg)
                return True, msg
            time.sleep(0.12)

        msg = "GemLatch 进程已启动，但端口监听超时，请查看下方日志。"
        self._emit_log("warn", msg)
        return False, msg

    def _pump_stream(self, proc: subprocess.Popen, stream, level: str) -> None:
        if stream is None:
            return
        try:
            for line in iter(stream.readline, ""):
                if not line:
                    break
                self._emit_log(level, line)
        except Exception:
            pass
        finally:
            try:
                stream.close()
            except Exception:
                pass

    def _watch_exit(self, proc: subprocess.Popen) -> None:
        code = proc.wait()
        with self._lock:
            is_current = self._proc is proc
            intentional = self._stopping
            if is_current:
                self._proc = None
                self._managed_pid = None
        if not intentional:
            self._emit_log("warn", f"托管的 gemlatch 进程已退出（退出码 {code}）。")
        self.process_exited.emit(int(code))

    @staticmethod
    def _tcp_open(host: str, port: int) -> bool:
        try:
            with socket.create_connection((host, port), timeout=0.35):
                return True
        except OSError:
            return False

    # --- Public async controls ---

    def start(self, config: AppConfig) -> None:
        self._run_async("启动服务", lambda: self._start_sync(config))

    def stop(self, config: AppConfig, stop_external: bool = True) -> None:
        self._run_async(
            "停止服务", lambda: self._stop_sync(config.port, stop_external=stop_external)
        )

    def restart(self, config: AppConfig) -> None:
        def _do() -> tuple[bool, str]:
            ok_stop, msg_stop = self._stop_sync(config.port, stop_external=True)
            if not ok_stop:
                return False, msg_stop
            return self._start_sync(config)

        self._run_async("重启服务", _do)

    def apply_primary_workspace(
        self,
        config: AppConfig,
        new_path: str,
        live_health: GatewayHealth | None,
    ) -> None:
        """Hot-switch --root when possible, or restart if read-roots/flags changed."""
        target = normalize_path(new_path)
        if not Path(target).is_dir():
            msg = f"目标目录不存在，无法切换：{target}"
            self._emit_log("error", msg)
            self.operation_finished.emit(False, msg)
            return

        if not live_health or not live_health.running:
            self._emit_log(
                "info", f"已设置默认主工作区：{target}（当前服务未运行，启动后生效）"
            )
            self.operation_finished.emit(True, "已更新默认主工作区")
            return

        if config_requires_restart(config, live_health):
            self._emit_log(
                "info",
                "检测到协同读写目录或启动参数与当前运行实例不一致，将自动重启以同步生效...",
            )
            self.restart(config)
            return

        if same_path(live_health.root, target):
            self._emit_log("info", f"主工作区已是当前目录：{target}")
            self.operation_finished.emit(True, "主工作区未变化")
            return

        def _hot_switch() -> tuple[bool, str]:
            exe = normalize_path(config.gemlatch_exe)
            cmd = [exe, "workspace", "set", target, "--port", str(int(config.port))]
            self._emit_log("info", f"正在毫秒热切换主工作区 -> {target}")
            try:
                res = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=6,
                    creationflags=CREATE_NO_WINDOW,
                )
            except Exception as exc:
                self._emit_log("warn", f"热切换命令执行失败（{exc}），改为自动重启应用...")
                ok_stop, msg_stop = self._stop_sync(config.port, stop_external=True)
                if not ok_stop:
                    return False, msg_stop
                return self._start_sync(config)

            if res.returncode == 0:
                self._emit_log("success", f"热切换成功！当前主工作区：{target}")
                return True, f"已热切至 {Path(target).name}"

            detail = (res.stderr or res.stdout or "").strip()
            self._emit_log(
                "warn",
                f"热切换返回退出码 {res.returncode}（{detail}），正在自动重启应用新工作区...",
            )
            ok_stop, msg_stop = self._stop_sync(config.port, stop_external=True)
            if not ok_stop:
                return False, msg_stop
            return self._start_sync(config)

        self._run_async("切换主工作区", _hot_switch)

    def shutdown_managed(self) -> None:
        """Synchronously terminate managed gemlatch.exe when launcher exits."""
        with self._lock:
            proc = self._proc
            self._stopping = True
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        with self._lock:
            self._proc = None
            self._managed_pid = None
        self._job.close()
