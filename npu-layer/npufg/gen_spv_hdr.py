#!/usr/bin/env python3
"""Generate embedded C++ SPIR-V headers (*_spv.h) from compiled .spv files for VELA_npufg."""
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
SPV_DIR = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else (HERE / "spv")
OUT_DIR = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else (HERE / "spv_hdr")
OUT_DIR.mkdir(parents=True, exist_ok=True)

SPECS = [
    ("pack_mlfi_s1",    "pack_mlfi_s1_spv"),
    ("pack_mlfi_qrgb",  "pack_mlfi_qrgb_spv"),
    ("pack_mlfi_qrgb_half", "pack_mlfi_qrgb_half_spv"),
    ("pack_mlfi_fused", "pack_mlfi_fused_spv"),
    ("pack_rife",       "pack_rife_spv"),
    ("decode_mlfi_s1",  "decode_mlfi_s1_spv"),
    ("decode_mlfi_s3",  "decode_mlfi_s3_spv"),
    ("decode_rife",       "decode_rife_spv"),
    ("decode_rife_hires", "decode_rife_hires_spv"),
    ("refine_rife_unilat","refine_rife_unilat_spv"),
    ("splat_flow",      "splat_flow_spv"),
    ("bridge_mlfi",     "kBridgeMlfiSpv"),
    ("bridge_gamemv",   "bridge_gamemv_spv"),
    ("warp_mlfi",       "warp_mlfi_spv"),
    ("warp_mlfi_ubo",   "warp_mlfi_ubo_spv"),
    ("warp_mlfi_clean", "warp_mlfi_clean_spv"),
    ("warp_mlfi_flat",  "warp_mlfi_flat_spv"),
    ("warp_mlfi_gm0_clean", "warp_mlfi_gm0_clean_spv"),
    ("warp_mlfi_gm0_ghost", "warp_mlfi_gm0_ghost_spv"),
    ("warp_mlfi_gm0_hud", "warp_mlfi_gm0_hud_spv"),
    ("warp_mlfi_hud_ind", "warp_mlfi_hud_ind_spv"),
    ("warp_mlfi_hdr",   "warp_mlfi_hdr_spv"),
    ("warp_mlfi_10bit", "warp_mlfi_10bit_spv"),
    ("fg10_mv",         "fg10_mv_spv"),
    ("fg10_mv64",       "fg10_mv64_spv"),
    ("fg10_mv64_jfa",   "fg10_mv64_jfa_spv"),
    ("edge_snap480",    "edge_snap480_spv"),
    ("edge_snap480_p1", "edge_snap480_p1_spv"),
    ("edge_snap480_p2", "edge_snap480_p2_spv"),
    ("pan_est",         "pan_est_spv"),
    ("pan_est_m0",      "pan_est_m0_spv"),
    ("pan_est_m1",      "pan_est_m1_spv"),
    ("pan_est_m2",      "pan_est_m2_spv"),
    ("pan_est_m3",      "pan_est_m3_spv"),
    ("pan_est_m4",      "pan_est_m4_spv"),
    ("pan_est_m5",      "pan_est_m5_spv"),
    ("pan_est_m6",      "pan_est_m6_spv"),
    ("pan_est_m7",      "pan_est_m7_spv"),
    ("overlay_mini",    "overlay_mini_spv"),
    ("crt_beam120",     "crt_beam120_spv"),
    ("extract_hud",     "extract_hud_spv"),
    ("compare_wipe",    "compare_wipe_spv"),
    ("depth_guide_fg",  "depth_guide_fg_spv"),
    ("blind_hud",       "blind_hud_spv"),
    ("blind_hud_m0",    "blind_hud_m0_spv"),
    ("blind_hud_m1",    "blind_hud_m1_spv"),
    ("blind_hud_m20",   "blind_hud_m20_spv"),
    ("blind_hud_m21",   "blind_hud_m21_spv"),
    ("blind_hud_m3",    "blind_hud_m3_spv"),
    ("blind_hud_m4",    "blind_hud_m4_spv"),
    ("blind_hud_m5",    "blind_hud_m5_spv"),
    ("blind_hud_m6",    "blind_hud_m6_spv"),
    ("gm0_tile",        "gm0_tile_spv"),
]

for name, sym in SPECS:
    spv_path = SPV_DIR / f"{name}.spv"
    if not spv_path.exists():
        raise FileNotFoundError(f"Missing compiled SPIR-V: {spv_path}")
    data = spv_path.read_bytes()
    assert len(data) % 4 == 0, f"{spv_path} not 4-byte aligned"
    words = [f"0x{int.from_bytes(data[i:i+4], 'little'):08x}" for i in range(0, len(data), 4)]
    lines = [", ".join(words[i:i+8]) for i in range(0, len(words), 8)]
    hdr = (
        f"/* Auto-generated from shaders/{name}.comp */\n"
        f"#pragma once\n"
        f"static const unsigned int {sym}[] = {{\n  "
        + ",\n  ".join(lines)
        + "\n};\n"
    )
    (OUT_DIR / f"{name}_spv.h").write_text(hdr, encoding="utf-8", newline="\n")
    print(f"Wrote {name}_spv.h ({sym}: {len(words)} words, {len(data)} bytes)")
