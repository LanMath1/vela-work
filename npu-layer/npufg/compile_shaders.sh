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
for bm in 0 1 20 21 3 4; do
  glslangValidator -V --target-env vulkan1.1 -DBH_ONLY_MODE=$bm -o "$W/spv/blind_hud_m${bm}.raw.spv" "$W/shaders/blind_hud.comp"
  spirv-val --target-env vulkan1.1 "$W/spv/blind_hud_m${bm}.raw.spv"
  spirv-opt -O "$W/spv/blind_hud_m${bm}.raw.spv" -o "$W/spv/blind_hud_m${bm}.spv"
  spirv-val --target-env vulkan1.1 "$W/spv/blind_hud_m${bm}.spv"
  rm -f "$W/spv/blind_hud_m${bm}.raw.spv"
  n=$((n + 1))
  echo "VALID [$n] blind_hud_m${bm}.spv ($(stat -c%s "$W/spv/blind_hud_m${bm}.spv") B)"
done
if command -v python3 >/dev/null 2>&1; then
  python3 "$W/gen_spv_hdr.py" "$W/spv" "$W/spv_hdr"
fi
echo "ALL $n SHADERS VALIDATED"
