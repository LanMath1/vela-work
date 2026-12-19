// Wave 1-3 unit test: VK_NV_low_latency2 ABI constants, VELA_FG_OP_HUDLESS wire op,
// scRGB perceptual forward/inverse roundtrip & highlight headroom, 4:3 active crop, and compare wipe math.
// Build: g++ -std=c++17 -O2 -I.. -I../npufg -I../../npu/src test_v029_reflex_hud.cpp -o t_v029 && ./t_v029
#include <algorithm>
#include <cmath>
#include <cstddef>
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

  // Wave 4.1A: VK_AMD_anti_lag ABI exact match against system headers (when available)
#ifdef VK_AMD_ANTI_LAG_EXTENSION_NAME
  {
    struct VelaPhysDevAntiLagFeaturesAMD { VkStructureType sType; void* pNext; VkBool32 antiLag; };
    struct VelaAntiLagPresentationInfoAMD { VkStructureType sType; void* pNext; uint32_t stage; uint64_t frameIndex; };
    struct VelaAntiLagDataAMD { VkStructureType sType; const void* pNext; uint32_t mode; uint32_t maxFPS; const VelaAntiLagPresentationInfoAMD* pPresentationInfo; };
    check("VK_AMD_anti_lag extension name",
          std::strcmp(VK_AMD_ANTI_LAG_EXTENSION_NAME, "VK_AMD_anti_lag") == 0);
    check("VK_AMD_anti_lag sType values",
          VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ANTI_LAG_FEATURES_AMD == 1000476000 &&
          VK_STRUCTURE_TYPE_ANTI_LAG_DATA_AMD == 1000476001 &&
          VK_STRUCTURE_TYPE_ANTI_LAG_PRESENTATION_INFO_AMD == 1000476002);
    check("VK_AMD_anti_lag enum values",
          VK_ANTI_LAG_MODE_DRIVER_CONTROL_AMD == 0 &&
          VK_ANTI_LAG_MODE_ON_AMD == 1 &&
          VK_ANTI_LAG_MODE_OFF_AMD == 2 &&
          VK_ANTI_LAG_STAGE_INPUT_AMD == 0 &&
          VK_ANTI_LAG_STAGE_PRESENT_AMD == 1);
    check("VK_AMD_anti_lag struct layout parity",
          sizeof(VelaPhysDevAntiLagFeaturesAMD) == sizeof(VkPhysicalDeviceAntiLagFeaturesAMD) &&
          sizeof(VelaAntiLagPresentationInfoAMD) == sizeof(VkAntiLagPresentationInfoAMD) &&
          sizeof(VelaAntiLagDataAMD) == sizeof(VkAntiLagDataAMD) &&
          offsetof(VelaPhysDevAntiLagFeaturesAMD, antiLag) == offsetof(VkPhysicalDeviceAntiLagFeaturesAMD, antiLag) &&
          offsetof(VelaAntiLagPresentationInfoAMD, frameIndex) == offsetof(VkAntiLagPresentationInfoAMD, frameIndex) &&
          offsetof(VelaAntiLagDataAMD, pPresentationInfo) == offsetof(VkAntiLagDataAMD, pPresentationInfo));
  }
#endif

  // Wave 4.1A: Closed-loop Reflex 1 / Anti-Lag 2 pacer verification
  {
    struct Pacer {
      double ctrlMs = 0.0, backoffMs = 0.0;
      uint64_t lastSleepNs = 0;
      double step(uint64_t curNs, uint32_t minIntUs, bool modeOn, bool boost,
                  double emaMs, double cpuMs, double cushionMs, double fgSelfMs, double jitterMs, int effM) {
        if (!modeOn) { ctrlMs = 0.0; backoffMs = 0.0; lastSleepNs = curNs; return 0.0; }
        uint64_t capWakeNs = 0;
        if (minIntUs > 200u && lastSleepNs > 0 && curNs >= lastSleepNs && (curNs - lastSleepNs) < (uint64_t)minIntUs * 2500ULL) {
          capWakeNs = lastSleepNs + (uint64_t)minIntUs * 1000ULL;
        }
        double maxJit = std::min(std::min(36.0, emaMs * 0.78), std::max(0.0, emaMs - cpuMs - 2.0));
        if (effM >= 3 && cpuMs < 2.0 && emaMs <= 30.0) maxJit = std::min(maxJit, 2.0);
        backoffMs = std::max(0.0, backoffMs - 0.04);
        double netCushion = cushionMs - std::min(fgSelfMs, emaMs * 0.65);
        double targetCushion = boost
            ? std::clamp(emaMs * 0.035 + 1.05 * jitterMs + backoffMs, 0.9, 2.4)
            : std::clamp(emaMs * 0.05 + 1.2 * jitterMs + backoffMs, 1.3, 3.3);
        double err = netCushion - targetCushion;
        if (err > 0.6) ctrlMs += std::min(err * ((err > 2.0) ? 0.28 : 0.20), 1.8);
        else if (err < -0.3) { ctrlMs = std::max(0.0, ctrlMs + err * 0.75); backoffMs = std::min(backoffMs + 0.20, 2.5); }
        ctrlMs = std::clamp(ctrlMs, 0.0, maxJit);
        uint64_t dynWakeNs = (ctrlMs >= 0.35) ? (curNs + (uint64_t)(ctrlMs * 1e6)) : 0ULL;
        uint64_t wakeNs = std::max(capWakeNs, dynWakeNs);
        uint64_t sleptNs = (wakeNs > curNs + 150000ULL) ? (wakeNs - curNs) : 0ULL;
        lastSleepNs = curNs + sleptNs;
        return (double)sleptNs * 1e-6;
      }
    };
    // 1) Old bug scenario: emaFrameMs=41.5, cushion=18.0, minIntUs=0 (old prevNs+8ms gave 0.0 ms!)
    Pacer p1{};
    double s1 = 0.0;
    for (int i = 0; i < 8; i++) s1 = p1.step((uint64_t)(i + 1) * 41500000ULL, 0u, true, true, 41.5, 4.0, 18.0, 4.5, 0.4, 2);
    check("Reflex 1 closed-loop uncapped drains cushion (>5 ms sleep)", s1 > 5.0);
    // 2) Backoff when cushion < target: ctrlMs rapidly drops toward 0
    double before = p1.ctrlMs;
    for (int i = 0; i < 8; i++) p1.step((uint64_t)(i + 10) * 41500000ULL, 0u, true, true, 41.5, 4.0, 4.5, 4.5, 0.4, 2);
    check("Reflex 1 backoff drops ctrlMs toward 0", p1.ctrlMs < before * 0.25 && p1.ctrlMs < 2.0);
    // 3) Explicit minIntUs / maxFPS=30 (33333 us) enforces 33.3 ms frame interval
    Pacer p3{};
    p3.step(100000000ULL, 33333u, true, true, 16.0, 4.0, 4.0, 3.0, 0.2, 2);
    double capSleep = p3.step(110000000ULL, 33333u, true, true, 16.0, 4.0, 4.0, 3.0, 0.2, 2);
    check("Reflex 1 / Anti-Lag 2 maxFPS=30 enforces 33.3 ms cadence", nearf(capSleep, 23.333, 0.05));
    // 4) Disabled mode sleeps 0.0 ms
    double offSleep = p1.step(900000000ULL, 33333u, false, false, 41.5, 4.0, 18.0, 4.5, 0.4, 2);
    check("Reflex 1 / Anti-Lag 2 OFF sleeps 0.0 ms", offSleep == 0.0 && p1.ctrlMs == 0.0);
  }

  std::printf("test_v029_reflex_hud: %d failures\n", g_fails);
  return g_fails ? 1 : 0;
}
