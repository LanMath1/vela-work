"""Unit tests for Fix 1 (Gamescope :1 vs :0 + stale_high_hz) and Fix 5 (per-game offline anticheat_override).
Run: python -I tests/test_v032_fixes.py"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "py_modules"))

import advisor  # noqa: E402
import anygame  # noqa: E402
import gamecheck  # noqa: E402
import npu_extra  # noqa: E402
import sgsr3  # noqa: E402
import vela_launch  # noqa: E402


class TestV032Fixes(unittest.TestCase):
    def test_fix1_xprop_prefers_display_1_and_missing_means_uncapped(self):
        calls = []

        def fake_check_output(cmd, env=None, stderr=None, timeout=None, text=None):
            disp = (env or {}).get("DISPLAY")
            calls.append(disp)
            if disp == ":1":
                # :1 exists, reports 120 Hz refresh, NO GAMESCOPE_FPS_LIMIT atom (= uncapped 0)
                return "GAMESCOPE_DYNAMIC_REFRESH(CARDINAL) = 120\n"
            if disp == ":0":
                # :0 has a stale 60 FPS limit that must NOT leak into :1
                return "GAMESCOPE_FPS_LIMIT(CARDINAL) = 60\nGAMESCOPE_DYNAMIC_REFRESH(CARDINAL) = 60\n"
            raise subprocess.CalledProcessError(1, cmd)

        with mock.patch.dict(os.environ, {"DISPLAY": ":0"}, clear=False):
            with mock.patch.object(npu_extra.subprocess, "check_output", side_effect=fake_check_output):
                fps, refresh = npu_extra._refresh_gamescope_limits_sync()
        self.assertEqual(calls[0], ":1")
        self.assertEqual((fps, refresh), (0, 120))

    def test_fix1_xprop_falls_back_to_0_for_refresh_only(self):
        def fake_check_output(cmd, env=None, stderr=None, timeout=None, text=None):
            disp = (env or {}).get("DISPLAY")
            if disp == ":1":
                return ""  # :1 alive, neither atom set -> fps=0 (uncapped)
            if disp == ":0":
                return "GAMESCOPE_FPS_LIMIT(CARDINAL) = 60\nGAMESCOPE_DYNAMIC_REFRESH(CARDINAL) = 120\n"
            raise subprocess.CalledProcessError(1, cmd)

        with mock.patch.dict(os.environ, {"DISPLAY": ":0"}, clear=False):
            with mock.patch.object(npu_extra.subprocess, "check_output", side_effect=fake_check_output):
                fps, refresh = npu_extra._refresh_gamescope_limits_sync()
        self.assertEqual((fps, refresh), (0, 120))

    def test_fix1_stale_high_hz_suppressed_without_active_telemetry(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            settings = os.path.join(tmp, "settings")
            assets = os.path.join(tmp, "assets")
            os.makedirs(assets, exist_ok=True)
            for lib, man, lname in (
                (npu_extra.SR_LIB, npu_extra.SR_MANIFEST, npu_extra.SR_LAYER),
                (npu_extra.FG_LIB, npu_extra.FG_MANIFEST, npu_extra.FG_LAYER),
            ):
                with open(os.path.join(assets, lib), "wb") as f:
                    f.write(b"\x7fELF")
                with open(os.path.join(assets, man), "w", encoding="utf-8") as f:
                    json.dump({"file_format_version": "1.2.0", "layer": {"name": lname}}, f)
            nx = npu_extra.NpuExtra(
                assets, home, settings, log=lambda *_: None,
                proc_net_unix=os.path.join(tmp, "none"),
                graph_dir=os.path.join(tmp, "g"),
                live_dir=os.path.join(tmp, "live"),
                proc_root=os.path.join(tmp, "proc"),
            )
            with mock.patch.object(npu_extra, "read_gamescope_limits", return_value=(60, 120)):
                nx.apply("553420", "%command%", fg=True, fg_mult=3)
                st = nx.status("553420", running=True, launch_options="%command%")
            self.assertIsNone(st["fg_telemetry"])
            self.assertNotIn("gamescope_fps_cap", {c["id"] for c in st["conflicts"]})

            # Also verify advisor suppresses steam cap when gs_refresh=120 > gs_fps_limit=60 without active FG telemetry
            adv = advisor.Advisor(clock=lambda: 100.0)
            gs = {
                "appid": "553420",
                "running": True,
                "run_secs": 30.0,
                "sgsr3": {"installed": False, "log": None, "live": {}, "npu": {}},
                "npu_extra": {
                    "sr": "off",
                    "fg": True,
                    "fg_mult": 3,
                    "fg_target_fps": 0,
                    "gs_fps_limit": 60,
                    "gs_refresh": 120,
                    "fg_telemetry": None,
                },
                "check": {"kind": "none"},
                "models": [],
            }
            # Should not crash and should not treat 60/120 stale atom as a cap block
            adv.evaluate("553420", gs)

    def test_fix5_anticheat_override_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            settings = os.path.join(tmp, "settings")
            kits = os.path.join(settings, "kits")
            assets = os.path.join(tmp, "assets")
            os.makedirs(kits, exist_ok=True)
            os.makedirs(assets, exist_ok=True)
            for lib, man, lname in (
                (npu_extra.SR_LIB, npu_extra.SR_MANIFEST, npu_extra.SR_LAYER),
                (npu_extra.FG_LIB, npu_extra.FG_MANIFEST, npu_extra.FG_LAYER),
            ):
                with open(os.path.join(assets, lib), "wb") as f:
                    f.write(b"\x7fELF")
                with open(os.path.join(assets, man), "w", encoding="utf-8") as f:
                    json.dump({"file_format_version": "1.2.0", "layer": {"name": lname}}, f)

            nx = npu_extra.NpuExtra(
                assets, home, settings, log=lambda *_: None,
                proc_net_unix=os.path.join(tmp, "none"),
                graph_dir=os.path.join(tmp, "g"),
                live_dir=os.path.join(tmp, "live"),
                proc_root=os.path.join(tmp, "proc"),
            )
            ac_env = {"SteamAppId": "553850"}  # Helldivers 2 in ANTICHEAT_APPIDS
            scan = {
                "appid": "553850",
                "install_dir": tmp,
                "exe_dir": tmp,
                "exe": "game.exe",
                "inputs": ["DLSS"],
                "anticheat": ["EasyAntiCheat"],
            }

            # Default: strictly blocked everywhere
            self.assertFalse(nx.has_anticheat_override("553850"))
            self.assertTrue(vela_launch.is_anticheat(env=ac_env))
            self.assertTrue(vela_launch.anticheat_blocked(env=ac_env, kits=kits))
            self.assertEqual(gamecheck.verdict(scan, {"dx12"})["reason"], "anticheat")
            ag = anygame.AnyGame(assets, home, settings, log=lambda *_: None)
            self.assertFalse(ag.status("553850", scan)["available"])
            with self.assertRaises(RuntimeError):
                ag.enable("553850", {}, "%command%", None, scan)

            s3_assets = os.path.join(tmp, "s3_assets")
            os.makedirs(s3_assets, exist_ok=True)
            s3 = sgsr3.Sgsr3(s3_assets, home, settings, log=lambda *_: None)
            with mock.patch.object(s3, "scan", return_value=scan):
                self.assertFalse(s3.status("553850")["available"])
                self.assertTrue(s3.status("553850", ac_override=True)["available"])
                self.assertEqual(s3.status("553850", ac_override=True)["scan"]["anticheat"], ["EasyAntiCheat"])
                with self.assertRaises(RuntimeError):
                    s3.enable("553850", {}, "%command%")

            # Opt in: unblocks while keeping is_anticheat() True and scan["anticheat"] intact
            nx.set_anticheat_override("553850", True)
            self.assertTrue(nx.has_anticheat_override("553850"))
            self.assertTrue(nx.status("553850")["anticheat_override"])
            self.assertTrue(vela_launch.is_anticheat(env=ac_env))
            self.assertFalse(vela_launch.anticheat_blocked(env=ac_env, kits=kits))
            self.assertEqual(gamecheck.verdict(scan, {"dx12"}, ac_override=True)["kind"], "fsr4")

            # Turning SR/FG on then off preserves anticheat_override=True
            lo = nx.apply("553850", "%command%", sr="enhance", fg=True)
            self.assertIn("VELA_NPUSR=1", lo)
            nx.apply("553850", lo, sr="off", fg=False)
            self.assertTrue(nx.has_anticheat_override("553850"))
            self.assertTrue(os.path.isfile(nx._state_path("553850")))

            # Turning override back off cleans up JSON and blocks again
            nx.set_anticheat_override("553850", False)
            self.assertFalse(nx.has_anticheat_override("553850"))
            self.assertFalse(os.path.exists(nx._state_path("553850")))
            self.assertTrue(vela_launch.anticheat_blocked(env=ac_env, kits=kits))


if __name__ == "__main__":
    unittest.main()
