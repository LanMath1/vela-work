"""Tests for Wave 1-4 plugin backend features (advisor power + base_fps_low, SM8650 v75, npu_extra presets & waves)."""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "py_modules"))

import advisor  # noqa: E402
import device  # noqa: E402
import npu_extra  # noqa: E402


def _make_game_state(base_fps, fg_state="active", gpu_busy=92.0):
    return {
        "running": True,
        "sgsr3": {"installed": False, "log": {}, "npu": {}},
        "check": {"reason": None},
        "anygame": {"installed": False},
        "model": "off",
        "device": {"soc": "SM8550"},
        "npu_extra": {
            "fg": True,
            "fg_ready": True,
            "fg_quality": "quality",
            "fg_mult": 2,
            "fg_cap": 0,
            "sr": "off",
            "fg_telemetry": {
                "state": fg_state,
                "mult": 2,
                "baseFps": base_fps,
                "shownFps": base_fps * 2.0,
                "npuMs": 3.0,
                "emaFrameMs": 1000.0 / max(base_fps, 1.0),
                "emaCpuMs": 8.0,
                "emaGpuQMs": 14.0,
            },
        },
        "run_secs": 30,
        "_gpu_busy_override": gpu_busy,
    }


def test_advisor_power_state_and_base_fps_low():
    with tempfile.TemporaryDirectory() as tmp:
        # 1. Charger connected
        ac_dir = os.path.join(tmp, "pwr_ac")
        os.makedirs(os.path.join(ac_dir, "ACAD"))
        os.makedirs(os.path.join(ac_dir, "BAT0"))
        open(os.path.join(ac_dir, "ACAD", "type"), "w").write("Mains\n")
        open(os.path.join(ac_dir, "ACAD", "online"), "w").write("1\n")
        open(os.path.join(ac_dir, "BAT0", "type"), "w").write("Battery\n")
        open(os.path.join(ac_dir, "BAT0", "status"), "w").write("Charging\n")
        open(os.path.join(ac_dir, "BAT0", "capacity"), "w").write("84\n")
        p_ac = advisor.read_power_state(ac_dir)
        assert p_ac["on_ac"] is True and p_ac["discharging"] is False and p_ac["capacity"] == 84

        # 2. Battery discharging
        bat_dir = os.path.join(tmp, "pwr_bat")
        os.makedirs(os.path.join(bat_dir, "ACAD"))
        os.makedirs(os.path.join(bat_dir, "BAT0"))
        open(os.path.join(bat_dir, "ACAD", "type"), "w").write("Mains\n")
        open(os.path.join(bat_dir, "ACAD", "online"), "w").write("0\n")
        open(os.path.join(bat_dir, "BAT0", "type"), "w").write("Battery\n")
        open(os.path.join(bat_dir, "BAT0", "status"), "w").write("Discharging\n")
        open(os.path.join(bat_dir, "BAT0", "capacity"), "w").write("42\n")
        p_bat = advisor.read_power_state(bat_dir)
        assert p_bat["on_ac"] is False and p_bat["discharging"] is True and p_bat["capacity"] == 42

        # 3. Missing sysfs -> safe Nones
        p_none = advisor.read_power_state(os.path.join(tmp, "missing"))
        assert p_none["on_ac"] is None and p_none["capacity"] is None

    # base_fps_low requires 2 consecutive polls below 28 FPS when FG active
    assert "base_fps_low" in advisor.VALID_IDS

    class FakeSampler:
        def sample(self, appid, pid=None, gpu_cur_mhz=None, gpu_max_mhz=None):
            return {"gpu_busy": 92.0, "cpu_max_core": 35.0, "gpu_clk_ratio": 0.95, "gpu_source": "mock"}

    adv = advisor.Advisor(sampler=FakeSampler(), confirm_polls=2)
    gs_low = _make_game_state(24.0)
    assert adv.evaluate("999", gs_low) is None  # poll 1 (hysteresis)
    hint = adv.evaluate("999", gs_low)         # poll 2 confirms
    assert hint is not None and hint["id"] == "base_fps_low" and hint["params"]["fps"] == 24.0


def test_device_sm8650_v75_preference():
    dev8650 = {"soc": device.SM8650, "gpu": "Adreno 750", "npu_arch": "v75"}
    with tempfile.TemporaryDirectory() as tmp:
        v75 = os.path.join(tmp, "v75")
        os.makedirs(v75)
        # Empty v75 dir -> fallback to v73 with anf_check=True
        pol_fb = device.policy(dev8650, v75_dirs=(v75,))
        assert pol_fb["npu_graphs"] == "v73" and pol_fb["anf_check"] is True
        # Add native v75 graph -> native v75 preferred
        open(os.path.join(v75, "sr.bin"), "wb").write(b"V75")
        pol_nat = device.policy(dev8650, v75_dirs=(v75,))
        assert pol_nat["npu_graphs"] == "v75" and pol_nat["graph_dir"] == v75 and pol_nat["anf_check"] is False


def test_npu_extra_waves_and_presets():
    with tempfile.TemporaryDirectory() as tmp:
        assets = os.path.join(tmp, "assets")
        home = os.path.join(tmp, "home")
        settings = os.path.join(tmp, "settings")
        gdir = os.path.join(tmp, "graphs")
        live_dir = os.path.join(tmp, "live")
        proc_root = os.path.join(tmp, "proc")
        for d in (assets, home, settings, gdir, proc_root):
            os.makedirs(d)
        for lib, man, lname in (
            (npu_extra.SR_LIB, npu_extra.SR_MANIFEST, npu_extra.SR_LAYER),
            (npu_extra.FG_LIB, npu_extra.FG_MANIFEST, npu_extra.FG_LAYER),
        ):
            open(os.path.join(assets, lib), "wb").write(b"\x7fELF")
            json.dump({"file_format_version": "1.2.0", "layer": {"name": lname}}, open(os.path.join(assets, man), "w"))
        for g in npu_extra.SR_GRAPHS + npu_extra.SR_CUNNY_HQ_GRAPHS + npu_extra.FG_GRAPHS:
            open(os.path.join(gdir, g), "wb").write(b"QNN")

        nx = npu_extra.NpuExtra(
            assets, home, settings, log=lambda *_: None,
            proc_net_unix=os.path.join(tmp, "no_proc"), graph_dir=gdir,
            live_dir=live_dir, proc_root=proc_root,
        )

        # Intent preset -> sharpest
        lo = nx.apply_intent_preset("777", "%command%", "sharpest")
        assert "VELA_NPUSR_MODEL=cunny_hq" in lo and "VELA_FG_QUALITY=ultra" in lo
        st = nx.status("777", running=False, launch_options=lo)
        assert st["intent_preset"] == "sharpest" and st["sr"] == "cunny_hq" and st["fg"] is True

        # Apply Wave 1-3 controls + verify tokens & live INI files
        lo = nx.apply(
            "777", lo,
            fg_reflex=False, fg_crt_beam=True, fg_hud_auto=True,
            fg_hud_offset=3, fg_hud_debug=True, fg_crop_4x3="on",
            fg_hw_pacing="off", compare=50, ac_auto_switch=True,
        )
        for tok in (
            "VELA_FG_REFLEX=0", "VELA_FG_CRT_BEAM=1", "VELA_FG_HUD_AUTO=1",
            "VELA_FG_HUD_OFFSET=3", "VELA_FG_HUD_DEBUG=1", "VELA_FG_CROP_4X3=1",
            "VELA_FG_HW_PACING=0", "VELA_FG_COMPARE=50", "VELA_NPUSR_COMPARE=50",
        ):
            assert tok in lo, f"Missing token {tok} in {lo}"

        fg_ini = open(nx.live_fg_path("777"), encoding="utf-8").read()
        sr_ini = open(nx.live_sr_path("777"), encoding="utf-8").read()
        assert "reflex=0\n" in fg_ini and "crt_beam=1\n" in fg_ini
        assert "hud_auto=1\n" in fg_ini and "hud_offset=3\n" in fg_ini and "hud_debug=1\n" in fg_ini
        assert "crop_4x3=1\n" in fg_ini and "hw_pacing=0\n" in fg_ini and "compare=50\n" in fg_ini
        assert "compare=50\n" in sr_ini

        # AC/Battery auto switch
        sw_bat = nx.apply_ac_auto_switch("777", lo, on_ac=False)
        assert sw_bat is not None
        assert nx.status("777")["intent_preset"] == "endurance"
        assert nx.status("777")["fg_quality"] == "fast"
        sw_ac = nx.apply_ac_auto_switch("777", sw_bat, on_ac=True)
        assert sw_ac is not None
        assert nx.status("777")["intent_preset"] == "balanced"
        assert nx.status("777")["fg_quality"] == "quality"

        # StreamBoost preset, Stream Cleanup, Esports Bypass, and streaming app detection
        lo_sb = nx.apply_intent_preset("778", "%command%", "streamboost")
        assert "VELA_NPUSR_DEBLOCK=2" in lo_sb
        st_sb = nx.status("778", running=False, launch_options=lo_sb, app_name="Moonlight")
        assert st_sb["intent_preset"] == "streamboost"
        assert st_sb["sr"] == "cunny" and st_sb["sr_res"] == "game"
        assert st_sb["sr_deblock"] == 2 and st_sb["fg_latency"] == "zerolag"
        assert st_sb["esports_bypass"] is False and st_sb["streaming_app"] == "moonlight"
        sr_sb_ini = open(nx.live_sr_path("778"), encoding="utf-8").read()
        assert "deblock=2\n" in sr_sb_ini

        # Esports Bypass writes fg=0 live while keeping VELA_NPUFG=1 armed
        lo_bp = nx.apply("778", lo_sb, esports_bypass=True, sr_deblock=3)
        assert "VELA_NPUFG=1" in lo_bp and "VELA_NPUSR_DEBLOCK=3" in lo_bp
        fg_bp_ini = open(nx.live_fg_path("778"), encoding="utf-8").read()
        assert fg_bp_ini.startswith("fg=0\n")
        st_bp = nx.status("778", running=True, launch_options=lo_bp, app_name="Chiaki4Deck")
        assert st_bp["esports_bypass"] is True and st_bp["fg"] is True and st_bp["fg_running"] is False
        assert st_bp["streaming_app"] == "chiaki"

        # Switching back to balanced clears sr_deblock and esports_bypass
        lo_bal = nx.apply_intent_preset("778", lo_bp, "balanced")
        assert "VELA_NPUSR_DEBLOCK" not in lo_bal
        st_bal = nx.status("778", running=False, launch_options=lo_bal, app_name="Cyberpunk 2077")
        assert st_bal["sr_deblock"] == 0 and st_bal["esports_bypass"] is False
        assert st_bal["streaming_app"] is None

        # Builtin upscaler preset keeps Universal NPU SR off while enabling FG
        lo_bi = nx.apply_intent_preset("779", "%command%", "balanced", builtin_upscaler=True)
        st_bi = nx.status("779", running=False, launch_options=lo_bi)
        assert st_bi["intent_preset"] == "balanced" and st_bi["sr"] == "off" and st_bi["fg"] is True

        # Switching to custom keeps current settings intact while dropping preset lock & AC auto-switch
        lo_cu = nx.apply_intent_preset("779", lo_bi, "custom")
        st_cu = nx.status("779", running=False, launch_options=lo_cu)
        assert st_cu["intent_preset"] == "custom" and st_cu["fg"] is True and st_cu["ac_auto_switch"] is False

        # Switching to off disables both SR and FG cleanly
        lo_off = nx.apply_intent_preset("779", lo_cu, "off")
        st_off = nx.status("779", running=False, launch_options=lo_off)
        assert st_off["sr"] == "off" and st_off["fg"] is False and "VELA_NPUFG" not in lo_off

        # Independent SR and FG presets (three-tab split)
        lo_s = nx.apply_sr_preset("780", "%command%", "balanced")
        st_s = nx.status("780", running=False, launch_options=lo_s)
        assert st_s["sr"] == "cunny" and st_s["sr_res"] == "game"
        assert st_s["sr_preset"] == "balanced" and st_s["fg"] is False

        lo_sf = nx.apply_fg_preset("780", lo_s, "endurance")
        st_sf = nx.status("780", running=False, launch_options=lo_sf)
        assert st_sf["fg"] is True and st_sf["fg_cap"] == 30 and st_sf["fg_quality"] == "fast"
        assert st_sf["fg_preset"] == "endurance"
        assert st_sf["sr"] == "cunny" and st_sf["sr_preset"] == "balanced"

        lo_sf2 = nx.apply_sr_preset("780", lo_sf, "sharpest")
        st_sf2 = nx.status("780", running=False, launch_options=lo_sf2)
        assert st_sf2["sr"] == "cunny_hq" and st_sf2["sr_preset"] == "sharpest"
        assert st_sf2["fg"] is True and st_sf2["fg_cap"] == 30 and st_sf2["fg_preset"] == "endurance"

        lo_man = nx.apply("780", lo_sf2, fg_mult=3)
        st_man = nx.status("780", running=False, launch_options=lo_man)
        assert st_man["fg_preset"] == "custom" and st_man["sr_preset"] == "sharpest"

        lo_ac = nx.apply("780", lo_man, ac_auto_switch=True)
        lo_bat = nx.apply_ac_auto_switch("780", lo_ac, on_ac=False)
        assert lo_bat is not None
        st_bat = nx.status("780", running=False, launch_options=lo_bat)
        assert st_bat["fg_preset"] == "endurance" and st_bat["sr"] == "cunny_hq" and st_bat["sr_preset"] == "sharpest"

        lo_sf_off_sr = nx.apply_sr_preset("780", lo_bat, "off")
        st_sf_off_sr = nx.status("780", running=False, launch_options=lo_sf_off_sr)
        assert st_sf_off_sr["sr"] == "off"
        assert st_sf_off_sr["fg"] is True and st_sf_off_sr["fg_preset"] == "endurance"

        lo_sbi = nx.apply_sr_preset("781", "%command%", "balanced", builtin_upscaler=True)
        st_sbi = nx.status("781", running=False, launch_options=lo_sbi)
        assert st_sbi["sr"] == "off" and st_sbi["fg"] is False


if __name__ == "__main__":
    test_advisor_power_state_and_base_fps_low()
    test_device_sm8650_v75_preference()
    test_npu_extra_waves_and_presets()
    print("test_v029_fg_sr_waves: PASS")
