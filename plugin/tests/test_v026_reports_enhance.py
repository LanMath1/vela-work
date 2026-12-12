"""Unit tests for v0.26 report bugfixes (VELA-ZNQ2Z5/YZEMTZ/KS5SXS/SYX4UF/ALKD7F) and sr_model='enhance'."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "py_modules"))

import npu_extra  # noqa: E402
import npu_updater  # noqa: E402
import profiles  # noqa: E402
import sgsr3  # noqa: E402


class TestV026ReportsAndEnhance(unittest.TestCase):
    def test_rootless_render_node_fallback_and_install_armada_glob(self):
        with tempfile.TemporaryDirectory() as td:
            cdsp = os.path.join(td, "fastrpc-cdsp")
            dropin = os.path.join(td, "armada-fastrpc.conf")
            shell = os.path.join(td, "fastrpc_shell_unsigned_3")
            for p in (cdsp, dropin, shell):
                open(p, "w", encoding="utf-8").close()

            orig_exists = os.path.exists
            orig_access = os.access

            def fake_exists(path):
                if path == "/dev/dma_heap/system":
                    return True
                if path == "/dev/dri/renderD128":
                    return True
                return orig_exists(path)

            def fake_access(path, mode):
                if path == "/dev/dma_heap/system":
                    return False
                if path == "/dev/dri/renderD128":
                    return True
                return orig_access(path, mode)

            with mock.patch("os.path.exists", side_effect=fake_exists), \
                 mock.patch("os.access", side_effect=fake_access):
                self.assertTrue(
                    npu_updater.rootless_os_ready(
                        cdsp_dev=cdsp,
                        dropin_paths=(dropin,),
                        shell_paths=(shell,),
                        dma_heap_dev="/dev/dma_heap/system",
                    )
                )

        inst_sh = os.path.join(ROOT, "..", "npu", "install-vela-npu.sh")
        if os.path.isfile(inst_sh):
            with open(inst_sh, "r", encoding="utf-8") as f:
                txt = f.read()
            self.assertIn("armada*", txt)
            self.assertIn(".wants", txt)

    def test_skip_source_sdk_tools(self):
        for tool in ("vbsp.exe", "vvis.exe", "vrad.exe", "studiomdl.exe", "hlmv.exe"):
            self.assertIsNotNone(sgsr3.SKIP_EXE.search(tool), f"Expected SKIP_EXE to match {tool}")

    def test_god_of_war_profile_and_forcexell(self):
        p = profiles.PROFILES.get("1593500")
        self.assertIsNotNone(p)
        self.assertEqual(p["name"], "God of War")
        self.assertEqual(profiles.EXES.get("gow.exe"), "1593500")
        self.assertEqual(p["ini"].get(("Spoofing", "Dxgi")), "true")

        low_off = sgsr3.ini_values({})
        self.assertEqual(low_off[("fakenvapi", "ForceXeLL")], "false")
        low_on = sgsr3.ini_values({"latency": True})
        self.assertEqual(low_on[("fakenvapi", "ForceXeLL")], "auto")

    def test_enhance_model_and_gamescope_fps_cap_conflict(self):
        self.assertEqual(npu_extra.normalize_sr_state("enhance"), ("enhance", "game"))
        self.assertEqual(npu_extra.normalize_sr_state("ENHANCE", "540p"), ("enhance", "540p"))

        with tempfile.TemporaryDirectory() as tmp:
            assets = os.path.join(tmp, "assets")
            home = os.path.join(tmp, "home")
            settings = os.path.join(tmp, "settings")
            gdir = os.path.join(tmp, "graphs")
            live_dir = os.path.join(tmp, "live")
            proc_root = os.path.join(tmp, "proc")
            for d in (assets, home, settings, gdir, live_dir, proc_root):
                os.makedirs(d)
            for lib, man, lname in (
                (npu_extra.SR_LIB, npu_extra.SR_MANIFEST, npu_extra.SR_LAYER),
                (npu_extra.FG_LIB, npu_extra.FG_MANIFEST, npu_extra.FG_LAYER),
            ):
                with open(os.path.join(assets, lib), "wb") as f:
                    f.write(b"\x7fELF")
                with open(os.path.join(assets, man), "w", encoding="utf-8") as f:
                    json.dump({"file_format_version": "1.2.0", "layer": {"name": lname}}, f)

            # Daemon intentionally down: enhance must still be selectable/ready while cunny is not ready
            nx = npu_extra.NpuExtra(
                assets, home, settings, log=lambda *_: None,
                proc_net_unix=os.path.join(tmp, "no_proc"), graph_dir=gdir,
                live_dir=live_dir, proc_root=proc_root,
            )
            models = {m["id"]: m for m in nx.sr_models()}
            self.assertIn("enhance", models)
            self.assertTrue(models["enhance"]["ready"])

            with mock.patch.object(npu_extra, "read_gamescope_limits", return_value=(60, 120)):
                nx.apply("553420", "%command%", sr="enhance", fg=True, fg_mult=3, sr_sharp=2)
                st = nx.status("553420", running=True, launch_options="%command%")
            self.assertEqual(st["sr"], "enhance")
            cids = {c["id"] for c in st["conflicts"]}
            self.assertIn("gamescope_fps_cap", cids)
            with open(nx.live_sr_path("553420"), "r", encoding="utf-8") as f:
                self.assertIn("sr=enhance", f.read())

    def test_nvidia_spoof_override(self):
        auto_vals = sgsr3.ini_values({"appid": "999999", "exe": "game.exe", "inputs": ["XeSS", "DLSS"]})
        self.assertEqual(auto_vals[("Spoofing", "Dxgi")], "false")
        on_vals = sgsr3.ini_values({"appid": "999999", "exe": "game.exe", "inputs": ["XeSS", "DLSS"], "nvidia_spoof": "on"})
        self.assertEqual(on_vals[("Spoofing", "Dxgi")], "true")
        off_vals = sgsr3.ini_values({"appid": "999999", "exe": "game.exe", "inputs": ["DLSS"], "nvidia_spoof": "off"})
        self.assertEqual(off_vals[("Spoofing", "Dxgi")], "false")
        # Even profile/quirk overrides are superseded when user picks explicit on/off
        cp_on = sgsr3.ini_values({"appid": "1091500", "exe": "Cyberpunk2077.exe", "inputs": ["DLSS", "XeSS"], "nvidia_spoof": "on"})
        self.assertEqual(cp_on[("Spoofing", "Dxgi")], "true")

        with tempfile.TemporaryDirectory() as td:
            home = os.path.join(td, "home")
            settings = os.path.join(td, "settings")
            assets = os.path.join(td, "assets", "sgsr3")
            sa = os.path.join(home, ".local", "share", "Steam", "steamapps")
            gdir = os.path.join(sa, "common", "SpoofTestGame")
            os.makedirs(os.path.join(assets, "dittosr"), exist_ok=True)
            os.makedirs(gdir, exist_ok=True)
            os.makedirs(settings, exist_ok=True)
            with open(os.path.join(sa, "appmanifest_999111.acf"), "w", encoding="utf-8") as f:
                f.write('"AppState"\n{\n\t"appid"\t"999111"\n\t"name"\t"SpoofTestGame"\n\t"installdir"\t"SpoofTestGame"\n}\n')
            with open(os.path.join(gdir, "Game.exe"), "wb") as f:
                f.write(b"MZ" + b"d3d12.dll\x00nvsdk_ngx_d3d12_init\x00" + b"\x00" * (1536 * 1024))
            with open(os.path.join(gdir, "libxess.dll"), "wb") as f:
                f.write(b"MZ" + b"\x00" * 1024)
            with open(os.path.join(assets, "OptiScaler.dll"), "wb") as f:
                f.write(b"OPTI")
            with open(os.path.join(assets, "OptiScaler.ini"), "w", encoding="utf-8") as f:
                f.write("[Spoofing]\nDxgi=auto\n")
            for fn in (sgsr3.FSR4VK, sgsr3.FFX_DLL, "OptiPatcher.asi"):
                with open(os.path.join(assets, fn), "wb") as f:
                    f.write(b"BIN")
            with open(os.path.join(assets, "VERSION.json"), "w", encoding="utf-8") as f:
                json.dump({"dll": "test", "fsr3_live": True}, f)

            s3 = sgsr3.Sgsr3(assets, home, settings, log=lambda *_: None)
            s3.enable("999111", {"mode": "balance"}, "%command%", mode="copy")
            with open(os.path.join(gdir, "OptiScaler.ini"), "r", encoding="utf-8") as f:
                self.assertIn("Dxgi=false", f.read())

            res_on = s3.set_nvidia_spoof("999111", "on")
            self.assertEqual(res_on, {"nvidia_spoof": "on", "reapplied": True})
            self.assertEqual(s3.get_override("999111"), {"exe": None, "proxy_dll": None})
            with open(os.path.join(gdir, "OptiScaler.ini"), "r", encoding="utf-8") as f:
                self.assertIn("Dxgi=true", f.read())

            s3.set_override("999111", proxy_dll="version.dll")
            self.assertEqual(s3.get_nvidia_spoof("999111"), "on")
            with self.assertRaises(ValueError):
                s3.set_nvidia_spoof("999111", "bogus")


if __name__ == "__main__":
    unittest.main()
