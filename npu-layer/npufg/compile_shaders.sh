#!/bin/sh
set -e
W=${1:-/w}
mkdir -p "$W/spv" "$W/spv_hdr"
n=0
for f in "$W/shaders"/*.comp; do
  b=$(basename "$f" .comp)
  glslangValidator -V --target-env vulkan1.1 -o "$W/spv/${b}.raw.spv" "$f"
  spirv-val --target-env vulkan1.1 "$W/spv/${b}.raw.spv"
  spirv-opt -O "$W/spv/${b}.raw.spv" -o "$W/spv/${b}.spv"
  spirv-val --target-env vulkan1.1 "$W/spv/${b}.spv"
  rm -f "$W/spv/${b}.raw.spv"
  n=$((n + 1))
  echo "VALID [$n] ${b}.spv ($(stat -c%s "$W/spv/${b}.spv") B)"
done
for bm in 0 1 20 21 3 4 5 6; do
  glslangValidator -V --target-env vulkan1.1 -DBH_ONLY_MODE=$bm -DBH_SKIP_DEHUD=1 -DBH_PAN_UBO=1 -o "$W/spv/blind_hud_m${bm}.raw.spv" "$W/shaders/blind_hud.comp"
  spirv-val --target-env vulkan1.1 "$W/spv/blind_hud_m${bm}.raw.spv"
  spirv-opt -O "$W/spv/blind_hud_m${bm}.raw.spv" -o "$W/spv/blind_hud_m${bm}.spv"
  spirv-val --target-env vulkan1.1 "$W/spv/blind_hud_m${bm}.spv"
  rm -f "$W/spv/blind_hud_m${bm}.raw.spv"
  n=$((n + 1))
  echo "VALID [$n] blind_hud_m${bm}.spv ($(stat -c%s "$W/spv/blind_hud_m${bm}.spv") B)"
done
for pm in 0 1 2 3 4 5 6 7; do
  glslangValidator -V --target-env vulkan1.1 -DPAN_ONLY_MODE=$pm -DPAN_WRITE_UBO=1 -o "$W/spv/pan_est_m${pm}.raw.spv" "$W/shaders/pan_est.comp"
  spirv-val --target-env vulkan1.1 "$W/spv/pan_est_m${pm}.raw.spv"
  spirv-opt -O "$W/spv/pan_est_m${pm}.raw.spv" -o "$W/spv/pan_est_m${pm}.spv"
  spirv-val --target-env vulkan1.1 "$W/spv/pan_est_m${pm}.spv"
  rm -f "$W/spv/pan_est_m${pm}.raw.spv"
  n=$((n + 1))
  echo "VALID [$n] pan_est_m${pm}.spv ($(stat -c%s "$W/spv/pan_est_m${pm}.spv") B)"
done
compile_variant() {
  out="$1"; src="$2"; shift 2
  glslangValidator -V --target-env vulkan1.1 "$@" -o "$W/spv/${out}.raw.spv" "$W/shaders/${src}.comp"
  spirv-val --target-env vulkan1.1 "$W/spv/${out}.raw.spv"
  spirv-opt -O "$W/spv/${out}.raw.spv" -o "$W/spv/${out}.spv"
  spirv-val --target-env vulkan1.1 "$W/spv/${out}.spv"
  rm -f "$W/spv/${out}.raw.spv"
  n=$((n + 1))
  echo "VALID [$n] ${out}.spv ($(stat -c%s "$W/spv/${out}.spv") B)"
}
compile_variant pack_mlfi_qrgb_half pack_mlfi_qrgb -DPACK_WRITE_HALF=1
compile_variant edge_snap480_p1     edge_snap480   -DES_PASS=1 -DES_PAN_UBO=1
compile_variant edge_snap480_p2     edge_snap480   -DES_PASS=2 -DES_PAN_UBO=1 -DES_WRITE_BBOX=1
compile_variant warp_mlfi_ubo       warp_mlfi      -DWARP_PAN_UBO=1
compile_variant warp_mlfi_clean     warp_mlfi      -DWARP_CLEAN_TILE=1 -DWARP_PAN_UBO=1 -DWARP_IND_LIST=1
compile_variant warp_mlfi_gm0_clean warp_mlfi      -DWARP_CLEAN_TILE=1 -DWARP_PAN_UBO=1 -DWARP_IND_LIST=1 -DWARP_GM0_CLEAN=1
compile_variant warp_mlfi_gm0_ghost warp_mlfi      -DWARP_CLEAN_TILE=1 -DWARP_PAN_UBO=1 -DWARP_IND_LIST=1 -DWARP_GM0_CLEAN=1 -DWARP_GM0_GHOST=1
compile_variant warp_mlfi_gm0_hud   warp_mlfi      -DWARP_PAN_UBO=1 -DWARP_IND_LIST=1 -DWARP_GM0_HUD=1
compile_variant warp_mlfi_hud_ind   warp_mlfi      -DWARP_PAN_UBO=1 -DWARP_IND_LIST=1
if command -v python3 >/dev/null 2>&1; then
  python3 "$W/gen_spv_hdr.py" "$W/spv" "$W/spv_hdr"
fi
echo "ALL $n SHADERS VALIDATED"
