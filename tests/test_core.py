"""Core unit & smoke tests for GemLatch Desktop Launcher."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from launcher.config_store import (
    ConfigStore,
    active_read_roots,
    build_mcp_url,
    effective_unrestricted_fs,
    mask_secret_key,
    normalize_path,
    read_secret_key,
    same_path,
)
from launcher.gateway_manager import (
    build_launch_command,
    config_requires_restart,
    find_listening_pid,
    parse_read_roots_from_workspace_json,
)
from launcher.health_monitor import query_windows_service_state
from launcher.models import AppConfig, GatewayHealth, WorkspaceItem

SAMPLE_EXE = r"D:\Tools\gemlatch\gemlatch.exe"
SAMPLE_ALLOWLIST = r"D:\Tools\gemlatch\allowlist.toml"
SAMPLE_KEY = r"D:\Tools\gemlatch\secret.key"
SAMPLE_MAIN_WS = r"D:\Projects\alpha-project"
SAMPLE_SHARED_WS = r"D:\Projects\shared-assets"
SAMPLE_OTHER_WS = r"D:\Projects\beta-demo"


def _sample_config(**overrides) -> AppConfig:
    cfg = AppConfig(
        gemlatch_exe=SAMPLE_EXE,
        allowlist_path=SAMPLE_ALLOWLIST,
        key_file_path=SAMPLE_KEY,
        public_domain="https://mcp.example.com",
        primary_workspace=SAMPLE_MAIN_WS,
        workspaces=[
            WorkspaceItem(path=SAMPLE_MAIN_WS, read_only=False),
            WorkspaceItem(path=SAMPLE_SHARED_WS, read_only=True),
            WorkspaceItem(path=SAMPLE_OTHER_WS, read_only=False),
        ],
    )
    for k, v in overrides.items():
        setattr(cfg, k, v)
    return cfg


class LauncherCoreTests(unittest.TestCase):
    def test_path_normalization_and_comparison(self) -> None:
        self.assertEqual(normalize_path(' "D:/Projects/demo/" '), r"D:\Projects\demo")
        self.assertEqual(normalize_path("D:\\"), "D:\\")
        self.assertEqual(normalize_path("D:"), "D:\\")
        self.assertTrue(same_path("d:/projects/demo\\", r"D:\PROJECTS\DEMO"))

    def test_masking_and_mcp_url(self) -> None:
        fake_key = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789abcdefg"
        masked = mask_secret_key(fake_key)
        self.assertTrue(masked.startswith("ABCDEF"))
        self.assertTrue(masked.endswith("defg"))
        self.assertNotIn("GHIJKLMN", masked)

        full_url = build_mcp_url("mcp.example.com/", fake_key, masked=False)
        self.assertEqual(full_url, f"https://mcp.example.com/mcp/{fake_key}")
        masked_url = build_mcp_url("https://mcp.example.com", fake_key, masked=True)
        self.assertEqual(masked_url, f"https://mcp.example.com/mcp/{masked}")

    def test_config_store_roundtrip_and_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            store = ConfigStore(cfg_path)
            cfg = store.load()
            self.assertTrue(cfg_path.is_file())
            self.assertEqual(cfg.public_domain, "")
            self.assertEqual(cfg.workspaces, [])

            saved = _sample_config()
            saved.workspaces.append(
                WorkspaceItem(path="d:/projects/beta-demo/", read_only=True)
            )
            store.save(saved)
            reloaded = store.load()
            self.assertEqual(len(reloaded.workspaces), 3)
            self.assertEqual(active_read_roots(reloaded), [SAMPLE_SHARED_WS])
            self.assertTrue(
                any(same_path(w.path, SAMPLE_OTHER_WS) for w in reloaded.workspaces)
            )

    def test_portable_bundle_auto_discovery_and_move_self_heal(self) -> None:
        with tempfile.TemporaryDirectory() as td1, tempfile.TemporaryDirectory() as td2:
            bundle1 = Path(td1)
            (bundle1 / "gemlatch").mkdir()
            (bundle1 / "gemlatch" / "gemlatch.exe").write_bytes(b"MZ")
            (bundle1 / "gemlatch" / "allowlist.toml").write_text("", encoding="utf-8")

            store1 = ConfigStore(bundle1 / "config.json")
            cfg1 = store1.load()
            self.assertTrue(
                same_path(cfg1.gemlatch_exe, str(bundle1 / "gemlatch" / "gemlatch.exe"))
            )
            self.assertEqual(cfg1.public_domain, "")
            self.assertEqual(cfg1.workspaces, [])

            # Simulate moving the portable folder (with config.json) to a new location
            bundle2 = Path(td2)
            (bundle2 / "gemlatch").mkdir()
            (bundle2 / "gemlatch" / "gemlatch.exe").write_bytes(b"MZ")
            (bundle2 / "gemlatch" / "allowlist.toml").write_text("", encoding="utf-8")
            (bundle2 / "config.json").write_text(
                (bundle1 / "config.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            (bundle1 / "gemlatch" / "gemlatch.exe").unlink()

            store2 = ConfigStore(bundle2 / "config.json")
            cfg2 = store2.load()
            self.assertTrue(
                same_path(cfg2.gemlatch_exe, str(bundle2 / "gemlatch" / "gemlatch.exe"))
            )
            self.assertTrue(
                same_path(cfg2.key_file_path, str(bundle2 / "gemlatch" / "secret.key"))
            )

    def test_active_read_roots_excludes_primary(self) -> None:
        cfg = _sample_config(primary_workspace=SAMPLE_SHARED_WS)
        self.assertEqual(active_read_roots(cfg), [])

    def test_launch_command_construction(self) -> None:
        cfg = _sample_config(enable_read_image=True, unrestricted_fs=False)
        # Extra checked workspace auto-enables --unrestricted-fs for R/W access
        self.assertTrue(effective_unrestricted_fs(cfg))
        cmd = build_launch_command(cfg)
        self.assertIn("--root", cmd)
        self.assertIn(SAMPLE_MAIN_WS, cmd)
        self.assertIn("--read-root", cmd)
        self.assertIn(SAMPLE_SHARED_WS, cmd)
        self.assertIn("--enable-read-image", cmd)
        self.assertIn("--unrestricted-fs", cmd)
        self.assertNotIn("--enable-shell-exec", cmd)

        # Unchecking all extra workspaces returns to strict sandbox mode
        for w in cfg.workspaces:
            w.read_only = False
        self.assertFalse(effective_unrestricted_fs(cfg))
        cmd_sandbox = build_launch_command(cfg)
        self.assertNotIn("--unrestricted-fs", cmd_sandbox)
        self.assertNotIn("--read-root", cmd_sandbox)

    def test_restart_detection_vs_hot_switch(self) -> None:
        cfg = _sample_config()
        live_same = GatewayHealth(
            running=True,
            root=SAMPLE_OTHER_WS,
            read_roots=[SAMPLE_SHARED_WS],
            read_roots_known=True,
            extra_read_roots_count=1,
            unrestricted_fs=True,
        )
        self.assertFalse(config_requires_restart(cfg, live_same))

        live_ro_only = GatewayHealth(
            running=True,
            root=SAMPLE_MAIN_WS,
            read_roots=[SAMPLE_SHARED_WS],
            read_roots_known=True,
            extra_read_roots_count=1,
            unrestricted_fs=False,
        )
        self.assertTrue(config_requires_restart(cfg, live_ro_only))

        live_diff_ro = GatewayHealth(
            running=True,
            root=SAMPLE_OTHER_WS,
            read_roots=[],
            read_roots_known=True,
            extra_read_roots_count=0,
            unrestricted_fs=False,
        )
        self.assertTrue(config_requires_restart(cfg, live_diff_ro))

    def test_parse_workspace_json_read_roots(self) -> None:
        sample = {
            "root": SAMPLE_MAIN_WS,
            "read_roots": [{"alias": "ro0", "root": SAMPLE_SHARED_WS}],
        }
        self.assertEqual(
            parse_read_roots_from_workspace_json(sample),
            [SAMPLE_SHARED_WS],
        )

    def test_secret_key_reader_and_windows_probes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            kf = Path(td) / "secret.key"
            sample_key = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789abcdefg"
            kf.write_text(sample_key + "\n", encoding="utf-8")
            key, err = read_secret_key(str(kf))
            self.assertEqual(key, sample_key)
            self.assertEqual(err, "")

        svc = query_windows_service_state("Cloudflared")
        self.assertIn(svc, ("Running", "Stopped", ""))
        pid, name = find_listening_pid(3006)
        if pid is not None:
            self.assertIsInstance(name, str)


if __name__ == "__main__":
    unittest.main()
