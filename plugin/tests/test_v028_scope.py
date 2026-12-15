"""Regression tests for the unified bug-report, GitHub Issues, and Discord scope:
1. Stale GAMESCOPE_FPS_LIMIT=60 suppression in npu_extra.py & advisor.py when gs_refresh > 60 without cap pinning.
2. report.py send() bounded wall-clock timeout and on_run_end -> build() kernel_snapshot preservation.
3. npu.py + presets.py + npu_extra.py fg_only self-check mode (FrameGen allowed on NPU, FSR4/SR stays on GPU).
4. presets.live_wanted() preserving manual npu=0 (Run FSR 4 on GPU) preference.
Run: python -I tests/test_v028_scope.py"""
import json
import os
import sys
import tempfile
import urllib.error
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if os.path.join(ROOT, "py_modules") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "py_modules"))

import advisor  # noqa: E402
import npu  # noqa: E402
import npu_extra  # noqa: E402
import presets  # noqa: E402
import report  # noqa: E402

tmp = tempfile.mkdtemp(prefix="vela_v028_")

# ---- 1. Stale GAMESCOPE_FPS_LIMIT=60 suppression on 120 Hz screen
npu_extra._GS_LIMIT_CACHE.update({"ts": 1e18, "fps": 60, "refresh": 120, "refreshing": False})
try:
    home = os.path.join(tmp, "home")
    live_dir = os.path.join(tmp, "live")
    assets1 = os.path.join(tmp, "assets")
    os.makedirs(home, exist_ok=True)
    os.makedirs(live_dir, exist_ok=True)
    os.makedirs(assets1, exist_ok=True)
    for fn in (npu_extra.SR_LIB, npu_extra.FG_LIB):
        open(os.path.join(assets1, fn), "w", encoding="utf-8").close()
    for mf in (npu_extra.SR_MANIFEST, npu_extra.FG_MANIFEST):
        with open(os.path.join(assets1, mf), "w", encoding="utf-8") as f:
            json.dump({"file_format_version": "1.2.0", "layer": {}}, f)
    nx = npu_extra.NpuExtra(
        assets1, home, os.path.join(tmp, "settings"),
        log=lambda *_: None, live_dir=live_dir,
    )
    nx.apply("123", "%command%", fg=True, fg_mult=2, fg_cap=40)
    with open(nx.fg_status_path("123"), "w", encoding="utf-8") as f:
        json.dump({"state": "active", "mult": 2, "baseFps": 40.0, "shownFps": 80.0, "ts": 1e18}, f)
    st_unpinned = nx.status("123", running=True, launch_options="VELA_NPUFG=1 %command%")
    assert not any(c["id"] == "gamescope_fps_cap" for c in st_unpinned["conflicts"]), st_unpinned["conflicts"]

    # Genuine cap pinned at 60 FPS even on 120 Hz display -> still warns!
    with open(nx.fg_status_path("123"), "w", encoding="utf-8") as f:
        json.dump({"state": "active", "mult": 2, "baseFps": 30.0, "shownFps": 60.0, "ts": 1e18}, f)
    st_pinned = nx.status("123", running=True, launch_options="VELA_NPUFG=1 %command%")
    assert any(c["id"] == "gamescope_fps_cap" for c in st_pinned["conflicts"]), st_pinned["conflicts"]

    adv = advisor.Advisor()
    adv.sampler.sample = lambda *a, **k: {"gpu_busy": 98.0, "cpu_max_core": 30.0, "gpu_clk_ratio": 1.0}
    gs_stale = {
        "running": True,
        "model": "fsr4",
        "models": [{"id": "fsr4", "ok": True}, {"id": "fsr4fast", "ok": True}],
        "device": {"soc": "SM8550"},
        "sgsr3": {"installed": True, "live": {"fastgrid": 0}, "log": {"sgsr3": True, "render": "960x540", "output": "1920x1080", "fps": 26.0}},
        "npu_extra": {
            "fg": True, "fg_mult": 2, "fg_cap": 0, "gs_fps_limit": 60, "gs_refresh": 120,
            "fg_telemetry": {"state": "active", "baseFps": 26.0, "shownFps": 52.0},
            "conflicts": [],
        },
    }
    adv_res = None
    for _ in range(3):
        adv_res = adv.evaluate("123", gs_stale)
    assert adv_res is not None and adv_res["id"] == "gpu_try_fsr4fast", adv_res
finally:
    npu_extra._GS_LIMIT_CACHE.update({"ts": 0.0, "fps": 0, "refresh": 0, "refreshing": False})

# ---- 2. report.py send() total deadline & on_run_end kernel_snapshot
class Done:
    def __init__(self, out):
        self.returncode, self.stdout = 0, out

kern_holder = {"lines": ["2026-12-14T19:27:25+01:00 armada kernel: arm-smmu 3da0000.iommu: Unhandled context fault: fsr=0x402 iova=0x0000000000000140"]}
def runner(args, **kw):
    if args[0] == "journalctl" and "_TRANSPORT=kernel" in args:
        return Done("\n".join(kern_holder["lines"]) + "\n")
    if args[0] == "journalctl":
        return Done("")
    return Done("")

r_settings = os.path.join(tmp, "r_settings")
r_home = os.path.join(tmp, "r_home")
r_logs = os.path.join(tmp, "r_logs")
os.makedirs(r_settings, exist_ok=True)
os.makedirs(r_home, exist_ok=True)
os.makedirs(r_logs, exist_ok=True)
log_path = os.path.join(r_logs, "100-20261214-192730.log")
with open(log_path, "w", encoding="utf-8") as f:
    f.write("[19:27:00] OptiScaler init\n[19:27:29] Exit\n")

class _S3Stub:
    logs_dir = r_logs
    def scan(self, a): return {}
    def kit(self, a): return {"log": "OptiScaler.log"}

R = report.Reporter(r_settings, r_home, tmp, s3=_S3Stub(), runner=runner, now=lambda: 1797272850.0, proc=os.path.join(tmp, "np"))
R._ended["100"] = 120.0
pend = R.on_run_end("100", log_path, summary={"sgsr3": True})
assert pend is not None and "gpu_faults" in pend["why"] and pend.get("kernel_snapshot"), pend

# Simulate dmesg/journal rotating by the time player hits Send
kern_holder["lines"] = []
pv = R.build("100", "fsr", "", "%command%", None, "Bloodborne", log_name=os.path.basename(log_path))
z = zipfile.ZipFile(os.path.join(r_settings, "reports", pv["id"] + ".zip"))
kgpu = z.read("kernel_gpu.txt").decode()
assert "captured at run end before dmesg rotated" in kgpu and "00000140" in kgpu, kgpu

# Bounded wall-clock deadline on send() even if every urlopen times out
R._cfg = lambda: {**R.cfg(), "relay_url": "https://example.invalid/report"}
R.set_cfg(relay_url="https://example.invalid/report")
calls = [0]
def failing_urlopen(req, **kw):
    calls[0] += 1
    assert kw.get("timeout", 999) <= 20.0, kw
    raise urllib.error.URLError("timed out")
R._urlopen = failing_urlopen
R._sleep = lambda *_: None
try:
    R.send(pv["id"])
    raise AssertionError("expected network error from send")
except RuntimeError as e:
    assert str(e).startswith("network:"), str(e)
assert calls[0] <= 3, calls[0]

# ---- 3. fg_only NPU service mode & live_wanted npu=0 preservation
fg_sock = "@fsr4npud_rife415_lite_288x160_pyr_gs16_b23"
proc_net = os.path.join(tmp, "proc_net_unix")
with open(proc_net, "w", encoding="utf-8") as f:
    f.write("Num       RefCount Protocol Flags    Type St Inode Path\n")
    f.write(f"00000000: 00000002 00000000 00010000 0001 01 12345 {fg_sock}\n")
npu_home = os.path.join(tmp, "npu_home")
ug = npu.user_graph_dir(npu_home)
ul = npu.user_lib_dir(npu_home)
os.makedirs(ug, exist_ok=True)
os.makedirs(ul, exist_ok=True)
open(os.path.join(ug, npu.FULL_GRAPHS[0]), "w", encoding="utf-8").close()
open(os.path.join(ul, npu.QNN_LIB), "w", encoding="utf-8").close()
diag_dir = os.path.join(tmp, "rt", "vela-npu", "diag")
os.makedirs(diag_dir, exist_ok=True)
with open(os.path.join(diag_dir, "status.json"), "w", encoding="utf-8") as f:
    json.dump({"fg_only": True, "last_error": ""}, f)
conf_dir = os.path.join(npu_home, ".config", "systemd", "user", f"{npu.UNIT}.d")
os.makedirs(conf_dir, exist_ok=True)
with open(os.path.join(conf_dir, "selfcheck.conf"), "w", encoding="utf-8") as f:
    f.write("[Service]\nEnvironment=FSR4NPUD_SELFCHECK=fg_only\n")

cdsp = os.path.join(tmp, "cdsp")
open(cdsp, "w", encoding="utf-8").close()
assets = os.path.join(tmp, "assets_fg")
os.makedirs(assets, exist_ok=True)
for fn in (npu.LIB, npu.MANIFEST, npu_extra.SR_LIB, npu_extra.SR_MANIFEST, npu_extra.FG_LIB, npu_extra.FG_MANIFEST):
    open(os.path.join(assets, fn), "w", encoding="utf-8").close()

n_fg = npu.Npu(assets, npu_home, os.path.join(tmp, "s_fg"), log=lambda *_: None,
               proc_net_unix=proc_net, cdsp_nodes=(cdsp,))
n_fg._runtime_dir = os.path.join(tmp, "rt")
svc_fg = n_fg.service(fresh=True)
assert svc_fg["fg_only"] is True and svc_fg["fg_running"] is True
assert svc_fg["running"] is False and svc_fg["reason"] == "fg_only"
assert svc_fg["selfcheck_mode"] == "fg_only"
assert n_fg.ready() is False
assert presets.npu_ready({"layer_found": True, "service": svc_fg}) is False
assert presets.hint({"kind": "fsr4", "model": "fsr4"}, {"npu": {"layer_found": True, "service": svc_fg}}) == {"id": "npu_selfcheck_off"}

nx_fg = npu_extra.NpuExtra(
    assets, npu_home, os.path.join(tmp, "s_fg"), log=lambda *_: None,
    proc_net_unix=proc_net,
    service_ok=lambda: bool(svc_fg["running"]),
    fg_service_ok=lambda: bool(svc_fg["running"] or (svc_fg["fg_only"] and svc_fg["fg_running"])),
)
assert nx_fg.fg_ready() is True and nx_fg.fg_rife_ready() is True
assert nx_fg.sr_ready() is False

# ---- 4. live_wanted preserves explicit npugpu=1 GPU fallback while still migrating legacy npu=0
npu_ok = {"layer_found": True, "service": {"installed": True, "running": True}}
assert presets.live_wanted("fsr4", npu_ok, cur_live={"model": "fsr4", "npu": 0, "npuexact": 1, "npugpu": 1}) == {
    "model": "fsr4", "npu": 0, "npuexact": None, "npugpu": 1
}
assert presets.live_wanted("fsr4", npu_ok, cur_live={"model": "fsr4", "npu": 0, "npuexact": 0}) == {
    "model": "fsr4", "npu": 2, "npuexact": 0
}
print("test_v028_scope: ALL CHECKS PASSED")
