"""Unit tests for Vela v0.26.0 FrameGen 2.5 (Proton Anti-Lag, Mini Overlay, and live/restart semantics)."""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "py_modules"))
import npu_extra  # noqa: E402
import sgsr3  # noqa: E402
import vela_launch  # noqa: E402


checks = 0


def ok(cond, msg):
    global checks
    checks += 1
    assert cond, msg


def _write_proc_env(proc_root, pid, pairs):
    pdir = os.path.join(proc_root, str(pid))
    os.makedirs(pdir, exist_ok=True)
    blob = b"\0".join(f"{k}={v}".encode("utf-8") for k, v in pairs.items()) + b"\0"
    with open(os.path.join(pdir, "environ"), "wb") as f:
        f.write(blob)


with tempfile.TemporaryDirectory() as tmp:
    assets = os.path.join(tmp, "assets")
    home = os.path.join(tmp, "home")
    settings = os.path.join(tmp, "settings")
    gdir = os.path.join(tmp, "graphs")
    live_dir = os.path.join(tmp, "live")
    proc_root = os.path.join(tmp, "proc")
    kits = os.path.join(settings, "kits")
    os.makedirs(assets)
    os.makedirs(home)
    os.makedirs(settings)
    os.makedirs(gdir)
    os.makedirs(proc_root)
    os.makedirs(kits)

    for lib, man, lname in (
        (npu_extra.SR_LIB, npu_extra.SR_MANIFEST, npu_extra.SR_LAYER),
        (npu_extra.FG_LIB, npu_extra.FG_MANIFEST, npu_extra.FG_LAYER),
    ):
        with open(os.path.join(assets, lib), "wb") as f:
            f.write(b"\x7fELF")
        with open(os.path.join(assets, man), "w", encoding="utf-8") as f:
            json.dump({"file_format_version": "1.2.0", "layer": {"name": lname}}, f)
    for g in npu_extra.FG_RIFE_GRAPHS:
        with open(os.path.join(gdir, g), "wb") as f:
            f.write(b"QNN")

    nx = npu_extra.NpuExtra(
        assets, home, settings, log=lambda *_: None,
        proc_net_unix=os.path.join(tmp, "no_proc"), graph_dir=gdir,
        live_dir=live_dir, proc_root=proc_root,
    )

    # 1. Default fg_anti_lag=False and fg_overlay=0 emit ZERO new tokens
    lo_default = nx.apply("1091500", "%command%", fg=True)
    ok("VELA_ANTI_LAG" not in lo_default, lo_default)
    ok("VELA_NPUFG_OVERLAY" not in lo_default, lo_default)
    st_default = nx.status("1091500", running=False, launch_options=lo_default)
    ok(st_default["fg_anti_lag"] is False, st_default)
    ok(st_default["fg_overlay"] == 0, st_default)

    # 2. Enabling fg_anti_lag emits VELA_ANTI_LAG=1 cleanly without polluting Steam launch options
    lo_al = nx.apply("1091500", lo_default, fg=True, fg_anti_lag=True)
    ok("VELA_ANTI_LAG=1" in lo_al, lo_al)
    ok("DXVK_CONFIG" not in lo_al and "VKD3D_SWAPCHAIN_LATENCY_FRAMES" not in lo_al, lo_al)
    ok(
        not any(w.get("id") == "manual_latency_1" for w in sgsr3.detect_launch_warnings(lo_al, appid="1091500")),
        "manual_latency_1 must not false-trigger when fg_anti_lag is active",
    )

    # 3. Running layer restart detection for fg_anti_lag vs zero-restart for fg_overlay
    _write_proc_env(proc_root, 4201, {
        "STEAM_COMPAT_APP_ID": "1091500",
        "VELA_NPUFG": "1",
        "VELA_NPUFG_LIVE_FILE": os.path.join(live_dir, "npufg-1091500.ini"),
    })
    st_mismatch = nx.status("1091500", running=True, launch_options=lo_al)
    ok(st_mismatch["fg_needs_restart"] is True, "toggling anti_lag ON while running without VELA_ANTI_LAG needs restart")

    _write_proc_env(proc_root, 4201, {
        "STEAM_COMPAT_APP_ID": "1091500",
        "VELA_NPUFG": "1",
        "VELA_NPUFG_LIVE_FILE": os.path.join(live_dir, "npufg-1091500.ini"),
        "VELA_ANTI_LAG": "1",
    })
    lo_ov2 = nx.apply("1091500", lo_al, fg=True, fg_overlay=2)
    ok("VELA_NPUFG_OVERLAY=2" in lo_ov2, lo_ov2)
    live_txt = open(nx.live_fg_path("1091500"), encoding="utf-8").read()
    ok("overlay=2" in live_txt, live_txt)
    st_match = nx.status("1091500", running=True, launch_options=lo_ov2)
    ok(st_match["fg_overlay"] == 2, st_match)
    ok(st_match["fg_needs_restart"] is False, "changing fg_overlay live must never require restart")

    # Turning overlay back to 1 updates ini without restart and keeps VELA_ANTI_LAG
    lo_ov1 = nx.apply("1091500", lo_ov2, fg=True, fg_overlay=1)
    ok("VELA_NPUFG_OVERLAY=1" in lo_ov1 and "VELA_ANTI_LAG=1" in lo_ov1, lo_ov1)
    ok("overlay=1" in open(nx.live_fg_path("1091500"), encoding="utf-8").read(), "live overlay=1")
    ok(nx.status("1091500", running=True, launch_options=lo_ov1)["fg_needs_restart"] is False, "live overlay=1 zero restart")

    # ensure_live preserves overlay when recreating missing ini
    os.remove(nx.live_fg_path("1091500"))
    written = nx.ensure_live()
    ok("1091500" in written, written)
    ok("overlay=1" in open(nx.live_fg_path("1091500"), encoding="utf-8").read(), "ensure_live overlay=1")

    # 4. vela_launch.apply_anti_lag_env tests
    # 4a. Activates from saved npu_extra/<appid>.json + prepends before user DXVK_CONFIG overrides
    user_env = {
        "STEAM_COMPAT_APP_ID": "1091500",
        "DXVK_CONFIG": "dxgi.maxFrameLatency = 3; dxgi.syncInterval = 0",
        "VKD3D_SWAPCHAIN_LATENCY_FRAMES": "3",
    }
    res_saved = vela_launch.apply_anti_lag_env(user_env, appid="1091500", kits=kits, args=["game.exe"])
    ok(res_saved["VELA_ANTI_LAG"] == "1", res_saved)
    ok(res_saved["VKD3D_SWAPCHAIN_LATENCY_FRAMES"] == "3", "must preserve explicit user VKD3D_SWAPCHAIN_LATENCY_FRAMES")
    dxvk_cfg = res_saved["DXVK_CONFIG"]
    ok("dxvk.latencySleep = True" in dxvk_cfg and "dxvk.disableNvLowLatency2 = True" in dxvk_cfg, dxvk_cfg)
    ok(dxvk_cfg.endswith("dxgi.maxFrameLatency = 3; dxgi.syncInterval = 0"), f"user override must trail defaults: {dxvk_cfg}")

    # 4b. Activates from VELA_ANTI_LAG=1 even without saved state and sets latency=2 when absent (queue >=2 avoids 1F FG stall)
    res_env = vela_launch.apply_anti_lag_env({"VELA_ANTI_LAG": "1"}, appid="999999", kits=kits, args=["game.exe"])
    ok(res_env["VKD3D_SWAPCHAIN_LATENCY_FRAMES"] == "2", res_env)
    ok("dxgi.maxFrameLatency = 2" in res_env["DXVK_CONFIG"], res_env)
    ok("d3d9.maxFrameLatency = 2" in res_env["DXVK_CONFIG"], res_env)

    # 4c. Skips when DISABLE_VELA_NPUFG=1 or anti-cheat
    res_dis = vela_launch.apply_anti_lag_env(
        {"VELA_ANTI_LAG": "1", "DISABLE_VELA_NPUFG": "1"},
        appid="1091500", kits=kits, args=["game.exe"],
    )
    ok("DXVK_CONFIG" not in res_dis and "VKD3D_SWAPCHAIN_LATENCY_FRAMES" not in res_dis, res_dis)

    ac_dir = os.path.join(tmp, "ac_game")
    os.makedirs(ac_dir)
    with open(os.path.join(ac_dir, "EasyAntiCheat_EOS.exe"), "wb") as f:
        f.write(b"MZ")
    res_ac = vela_launch.apply_anti_lag_env({"VELA_ANTI_LAG": "1"}, appid="1091500", kits=kits, args=["game.exe"], game_dir=ac_dir)
    ok("DXVK_CONFIG" not in res_ac and "VKD3D_SWAPCHAIN_LATENCY_FRAMES" not in res_ac, res_ac)

    # 5. Live 3-mode FrameGen response mode (fg_latency: microlag default, zerolag 0ms, buffered)
    ok(st_default["fg_latency"] == "microlag", st_default)
    ok("VELA_FG_LATENCY" not in lo_default, lo_default)
    ok("fg_latency=microlag" in open(nx.live_fg_path("1091500"), encoding="utf-8").read(), "live microlag")

    lo_zl = nx.apply("1091500", lo_ov1, fg=True, fg_latency="zerolag")
    ok("VELA_FG_LATENCY=zerolag" in lo_zl and "VELA_NPUFG_OVERLAY=1" in lo_zl, lo_zl)
    ok("fg_latency=zerolag" in open(nx.live_fg_path("1091500"), encoding="utf-8").read(), "live zerolag")
    st_zl = nx.status("1091500", running=True, launch_options=lo_ov1)
    ok(st_zl["fg_latency"] == "zerolag", st_zl)
    ok(st_zl["fg_needs_restart"] is False, "switching to zerolag live must never require restart")

    lo_buf = nx.apply("1091500", lo_zl, fg=True, fg_latency="buffered")
    ok("VELA_FG_LATENCY=buffered" in lo_buf and "VELA_FG_LATENCY=zerolag" not in lo_buf, lo_buf)
    ok("fg_latency=buffered" in open(nx.live_fg_path("1091500"), encoding="utf-8").read(), "live buffered")
    ok(nx.status("1091500", running=True, launch_options=lo_buf)["fg_needs_restart"] is False, "live buffered")

    lo_ml = nx.apply("1091500", lo_buf, fg=True, fg_latency="microlag")
    ok("VELA_FG_LATENCY=" not in lo_ml, lo_ml)
    ok("fg_latency=microlag" in open(nx.live_fg_path("1091500"), encoding="utf-8").read(), "back to live microlag")

    try:
        nx.apply("1091500", lo_ml, fg=True, fg_latency="invalid_mode")
        raise AssertionError("expected ValueError for invalid fg_latency")
    except ValueError:
        ok(True, "invalid fg_latency rejected")
    try:
        nx.apply("1091500", lo_ml, fg=True, fg_latency=True)
        raise AssertionError("expected ValueError for bool fg_latency")
    except ValueError:
        ok(True, "bool fg_latency rejected")

print(f"test_v026_fg25: {checks} checks, 0 failed")
