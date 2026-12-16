import json
import os
import pathlib
import re
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, os.path.join(str(ROOT), "py_modules"))

import npu_extra


def test_i18n_11_locales_parity_and_tsx_keys():
    i18n_dir = ROOT / "src" / "i18n"
    locales = sorted(i18n_dir.glob("*.json"))
    assert len(locales) == 11, f"Expected 11 i18n locale files, found {len(locales)}"

    en_data = json.loads((i18n_dir / "en.json").read_text(encoding="utf-8"))
    en_keys = set(en_data.keys())
    for loc in locales:
        data = json.loads(loc.read_text(encoding="utf-8"))
        ks = set(data.keys())
        assert ks == en_keys, f"{loc.name} key drift: missing={sorted(en_keys - ks)}, extra={sorted(ks - en_keys)}"
        empty = [k for k, v in data.items() if not isinstance(v, str) or not v.strip()]
        assert not empty, f"{loc.name} has empty translations for: {empty[:5]}"

    tsx_txt = (ROOT / "src" / "index.tsx").read_text(encoding="utf-8")
    used_literal_keys = set(re.findall(r'\bt\(\s*"([^"]+)"', tsx_txt))
    missing_in_en = sorted(k for k in used_literal_keys if k not in en_keys)
    assert not missing_in_en, f"index.tsx uses undefined i18n keys: {missing_in_en}"


def test_changelog_latest_plain_language():
    cl_path = ROOT.parent / "CHANGELOG.md"
    if not cl_path.is_file():
        return
    txt = cl_path.read_text(encoding="utf-8")
    sections = re.split(r"(?m)^##\s+", txt)
    assert len(sections) >= 2, "CHANGELOG.md has no version sections"
    latest = sections[1]
    assert "\u2014" not in latest, "Latest CHANGELOG section contains forbidden AI em-dash ('—')"
    banned = (
        "QAIRT", "HTP", "VTCM", "Crouton", "wave64", "SubOutJob",
        "DMA-buf", "PresentId", "/proc/net/unix", ".comp", "VkPipeline", "VkSwapchain",
    )
    hits = [tok for tok in banned if re.search(rf"(?<![\w/]){re.escape(tok)}(?!\w)", latest, re.I)]
    assert not hits, f"Latest CHANGELOG section contains banned internal jargon: {hits}"


def test_presets_reset_and_esports_bypass_invariants():
    for name, cfg in npu_extra.INTENT_PRESET_CFG.items():
        if name != "streamboost":
            assert cfg.get("sr_deblock") == 0, f"Preset {name} must explicitly clear sr_deblock=0"
            assert cfg.get("esports_bypass") is False, f"Preset {name} must explicitly clear esports_bypass=False"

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
        for g in npu_extra.SR_GRAPHS + npu_extra.FG_GRAPHS:
            open(os.path.join(gdir, g), "wb").write(b"QNN")

        nx = npu_extra.NpuExtra(
            assets, home, settings, log=lambda *_: None,
            proc_net_unix=os.path.join(tmp, "no_proc"), graph_dir=gdir,
            live_dir=live_dir, proc_root=proc_root,
        )
        lo = nx.apply_intent_preset("888", "%command%", "streamboost")
        assert "VELA_NPUFG=1" in lo and "VELA_NPUSR_DEBLOCK=2" in lo
        lo_bp = nx.apply("888", lo, esports_bypass=True)
        assert "VELA_NPUFG=1" in lo_bp
        assert open(nx.live_fg_path("888"), encoding="utf-8").read().startswith("fg=0\n")
        lo_bal = nx.apply_intent_preset("888", lo_bp, "balanced")
        assert "VELA_NPUSR_DEBLOCK" not in lo_bal
        st_bal = nx.status("888", launch_options=lo_bal)
        assert st_bal["sr_deblock"] == 0 and st_bal["esports_bypass"] is False


if __name__ == "__main__":
    test_i18n_11_locales_parity_and_tsx_keys()
    test_changelog_latest_plain_language()
    test_presets_reset_and_esports_bypass_invariants()
    print("test_retrospective_guards: PASS")
