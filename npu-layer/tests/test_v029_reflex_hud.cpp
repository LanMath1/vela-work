// Wave 1-3 unit test: VK_NV_low_latency2 ABI constants, VELA_FG_OP_HUDLESS wire op,
// scRGB perceptual forward/inverse roundtrip & highlight headroom, 4:3 active crop, and compare wipe math.
// Build: g++ -std=c++17 -O2 -I.. -I../npufg -I../../npu/src test_v029_reflex_hud.cpp -o t_v029 && ./t_v029
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>

#include "vulkan/vulkan_core.h"
#include "vela_fg_abi.h"

static int g_fails = 0;
static void check(const char* name, bool ok) {
  std::printf("%s %s\n", ok ? "PASS" : "FAIL", name);
  if (!ok) ++g_fails;
}

static bool nearf(float a, float b, float eps) {
  return std::fabs(a - b) <= eps;
}

int main() {
  // Wave 1: Vulkan VK_NV_low_latency2 ABI exact match against system headers
  check("VK_NV_low_latency2 extension name",
        std::strcmp(VK_NV_LOW_LATENCY_2_EXTENSION_NAME, "VK_NV_low_latency2") == 0);
  check("VK_NV_low_latency2 sType values",
        VK_STRUCTURE_TYPE_LATENCY_SLEEP_MODE_INFO_NV == 1000505000 &&
        VK_STRUCTURE_TYPE_LATENCY_SLEEP_INFO_NV == 1000505001 &&
        VK_STRUCTURE_TYPE_SET_LATENCY_MARKER_INFO_NV == 1000505002 &&
        VK_STRUCTURE_TYPE_GET_LATENCY_MARKER_INFO_NV == 1000505003 &&
        VK_STRUCTURE_TYPE_LATENCY_TIMINGS_FRAME_REPORT_NV == 1000505004 &&
        VK_STRUCTURE_TYPE_LATENCY_SUBMISSION_PRESENT_ID_NV == 1000505005 &&
        VK_STRUCTURE_TYPE_SWAPCHAIN_LATENCY_CREATE_INFO_NV == 1000505007);

  // Wave 2: VELA_FG_OP_HUDLESS enum value
  check("VELA_FG_OP_HUDLESS wire op == 2", VELA_FG_OP_HUDLESS == 2u);

  // Wave 2: 4:3 pillarbox active viewport crop detection math
  auto detect4x3Crop = [](uint32_t w, uint32_t h, bool forceOn, bool forceOff, uint32_t& outX, uint32_t& outW) -> bool {
    if (forceOff || w == 0 || h == 0) { outX = 0; outW = w; return false; }
    uint32_t w43 = (h * 4u + 1u) / 3u;
    if (forceOn && w > w43 + 8u) {
      outW = w43;
      outX = (w - w43) / 2u;
      return true;
    }
    if (w * 10u > h * 15u && w > w43 + 16u) {
      outW = w43;
      outX = (w - w43) / 2u;
      return true;
    }
    outX = 0; outW = w; return false;
  };
  {
    uint32_t x = 0, cw = 0;
    bool on = detect4x3Crop(1920, 1080, true, false, x, cw);
    check("4:3 crop 1920x1080 -> x=240 w=1440", on && x == 240 && cw == 1440);
    bool off = detect4x3Crop(1920, 1080, false, true, x, cw);
    check("4:3 crop forced off -> disabled", !off && x == 0 && cw == 1920);
  }

  // Wave 3: scRGB perceptual curve y = sqrt(x / (1 + x)) -> x = y^2 / (1 - y^2) roundtrip + headroom
  auto scRgbEnc = [](float x) -> float {
    float p = std::max(x, 0.0f);
    return std::sqrt(p / (1.0f + p));
  };
  auto scRgbDec = [](float y) -> float {
    float yc = std::clamp(y, 0.0f, 0.996f);
    float y2 = yc * yc;
    return y2 / std::max(1.0f - y2, 1e-4f);
  };
  check("scRGB 0.0 -> 0.0 roundtrip", nearf(scRgbDec(scRgbEnc(0.0f)), 0.0f, 1e-5f));
  check("scRGB 0.18 -> ~0.18 roundtrip", nearf(scRgbDec(scRgbEnc(0.18f)), 0.18f, 1e-4f));
  check("scRGB 1.0 -> ~1.0 roundtrip", nearf(scRgbDec(scRgbEnc(1.0f)), 1.0f, 1e-4f));
  check("scRGB 8.0 -> ~8.0 roundtrip", nearf(scRgbDec(scRgbEnc(8.0f)), 8.0f, 1e-3f));
  check("scRGB 12.0 SDR peak stays inside [0, 0.996]", scRgbEnc(12.0f) > 0.95f && scRgbEnc(12.0f) < 0.996f);

  // Wave 3: compare wipe split pixel math
  auto splitPixel = [](uint32_t outW, int pct) -> int {
    int c = std::clamp(pct, 0, 100);
    return (int)((outW * (uint32_t)c) / 100u);
  };
  check("compare 0% -> 0", splitPixel(1920, 0) == 0);
  check("compare 50% -> 960", splitPixel(1920, 50) == 960);
  check("compare 100% -> 1920", splitPixel(1920, 100) == 1920);

  std::printf("test_v029_reflex_hud: %d failures\n", g_fails);
  return g_fails ? 1 : 0;
}
