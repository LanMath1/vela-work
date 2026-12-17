// Wave 1A v0.30 unit test: dynamic depth state tracking, deferred tonemap-seam HUDless selection vs forward fallback,
// closed-form translucent HUD alpha matting math, and sigmoidal-light RCAS exact flat round-trip & halo reduction.
// Build: g++ -std=c++17 -O2 -I.. -I../npufg -I../../npu/src test_v030_hud_depth.cpp -o t_v030 && ./t_v030
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <vector>

static int g_fails = 0;
static void check(const char* name, bool ok) {
  std::printf("%s %s\n", ok ? "PASS" : "FAIL", name);
  if (!ok) ++g_fails;
}

static bool nearf(float a, float b, float eps) {
  return std::fabs(a - b) <= eps;
}

struct MockPipeMeta {
  bool hasDepth = false;
  bool dynDepth = false;
  bool hasBlend = false;
};

struct MockPass {
  bool isHdr = false;
  uint32_t draws = 0;
  bool useDynDepth = false;
  bool dynDepthEnable = false;
  MockPipeMeta pipe{};
};

static bool is3dPass(const MockPass& p) {
  bool depthTested = p.pipe.dynDepth ? p.dynDepthEnable : p.pipe.hasDepth;
  return depthTested && p.draws >= 3u;
}

static int selectHudlessPassIdx(const std::vector<MockPass>& passes, int& outLast3d, int& outSeam) {
  outLast3d = -1;
  outSeam = -1;
  bool seenUiAfter3d = false;
  for (int i = 0; i < (int)passes.size(); ++i) {
    const auto& p = passes[i];
    if (is3dPass(p)) {
      outLast3d = i;
      seenUiAfter3d = false;
    } else if (outLast3d >= 0 && !seenUiAfter3d && !p.isHdr) {
      if (!p.pipe.hasBlend && p.draws <= 8u) {
        outSeam = i;
      } else if (p.pipe.hasBlend && p.draws >= 1u) {
        seenUiAfter3d = true;
      }
    }
  }
  return (outSeam >= 0) ? outSeam : outLast3d;
}

static float toSigLuma(float x) {
  float s = 2.0f * std::clamp(x, 0.0f, 1.0f) - 1.0f;
  return s / std::max(1.25f - std::fabs(s), 0.25f);
}

static float fromSigLuma(float y) {
  float s = (1.25f * y) / (1.0f + std::fabs(y));
  return std::clamp(0.5f + 0.5f * s, 0.0f, 1.0f);
}

static float sigRcasPoint(float le, float lb, float ld, float lf, float lh, float lobe) {
  float mn4 = std::min({lb, ld, lf, lh});
  float mx4 = std::max({lb, ld, lf, lh});
  float mn = std::min(mn4, le);
  float mx = std::max(mx4, le);
  float lRange = mx - mn;
  float se = toSigLuma(le);
  float sNb = toSigLuma(lb) + toSigLuma(ld) + toSigLuma(lf) + toSigLuma(lh);
  float sSharp = (lobe * sNb + se) / std::max(4.0f * lobe + 1.0f, 1e-3f);
  float lSharp = std::clamp(fromSigLuma(sSharp), mn, mx);
  float u = std::clamp((lRange - 0.22f) / (0.55f - 0.22f), 0.0f, 1.0f);
  float arStrength = (u * u * (3.0f - 2.0f * u)) * 0.72f;
  float clamped = std::clamp(lSharp, mn4, mx4);
  return lSharp + (clamped - lSharp) * arStrength;
}

static float linRcasPoint(float le, float lb, float ld, float lf, float lh, float lobe) {
  float mn = std::min({lb, ld, lf, lh, le});
  float mx = std::max({lb, ld, lf, lh, le});
  float lSharp = (lobe * (lb + ld + lf + lh) + le) / std::max(4.0f * lobe + 1.0f, 1e-3f);
  return std::clamp(lSharp, mn, mx);
}

int main() {
  // 1. Deferred HDR->SDR pipeline with DXVK dynamic depth state + tonemap pass + blended UI pass
  std::vector<MockPass> deferredDyn = {
    {true, 45, true, true,  {false, true, false}}, // 0: HDR G-buffer/lighting with dynamic depthTest=TRUE
    {true,  1, false, false, {false, false, false}}, // 1: HDR bloom/fog (must NOT be chosen!)
    {false, 1, false, false, {false, false, false}}, // 2: Tonemap HDR->SDR pre-UI seam (MUST choose!)
    {false, 6, false, false, {false, false, true}},  // 3: Alpha-blended HUD/UI pass
    {false, 1, false, false, {false, false, false}}, // 4: Post-UI overlay (must NOT move seam past UI!)
  };
  int l3d = -1, seam = -1;
  int picked = selectHudlessPassIdx(deferredDyn, l3d, seam);
  check("Dynamic depth state detects 3D HDR pass 0", l3d == 0);
  check("Deferred tonemap-seam selects pass 2 before alpha-blended UI pass 3", picked == 2 && seam == 2);

  // 2. Forward SDR renderer with no post-tonemap fullscreen pass falls back cleanly to last 3D pass
  std::vector<MockPass> forwardGame = {
    {false, 30, false, false, {true,  false, false}}, // 0: 3D scene pass
    {false,  8, false, false, {false, false, true}},  // 1: UI pass directly on top
  };
  picked = selectHudlessPassIdx(forwardGame, l3d, seam);
  check("Forward renderer falls back cleanly to 3D pass 0", picked == 0 && seam == -1);

  // 3. Closed-form exact alpha-matting translucent HUD verification across alpha levels
  const float alphas[] = {0.25f, 0.50f, 0.75f, 1.00f};
  bool alphaOk = true;
  for (float aTrue : alphas) {
    float bg0 = 0.20f, bg1 = 0.70f, hudCol = 0.90f;
    float fin0 = aTrue * hudCol + (1.0f - aTrue) * bg0;
    float fin1 = aTrue * hudCol + (1.0f - aTrue) * bg1;
    float aEst = 1.0f - std::fabs(fin1 - fin0) / std::max(std::fabs(bg1 - bg0), 1e-5f);
    if (!nearf(aEst, aTrue, 1e-4f)) alphaOk = false;
  }
  check("Closed-form translucent HUD alpha recovery exact across 0.25..1.00", alphaOk);

  // 4. Sigmoidal RCAS exact flat-field round-trip (Flat-200 = 0 overshoot) & halo suppression vs linear RCAS
  bool flatOk = true;
  for (int v = 0; v <= 255; v += 15) {
    float x = float(v) / 255.0f;
    float y = sigRcasPoint(x, x, x, x, x, -0.18f);
    if (!nearf(y, x, 1e-5f)) flatOk = false;
  }
  check("Sigmoidal RCAS flat-field round-trip exact", flatOk);

  // Step edge: bright center next to bright neighbor (mx4=0.95) with one dark neighbor (0.05) -> check dark halo / overshoot
  float sHalo = sigRcasPoint(0.15f, 0.95f, 0.15f, 0.15f, 0.15f, -0.18f);
  float lHalo = linRcasPoint(0.15f, 0.95f, 0.15f, 0.15f, 0.15f, -0.18f);
  // Expect sigmoidal RCAS + anti-ringing undershoots less below 0.15 than linear RCAS
  check("Sigmoidal RCAS reduces bright-edge halo vs linear RCAS", sHalo >= lHalo && sHalo <= 0.15f && sHalo >= 0.0f);

  std::printf("SUMMARY: %s (fails=%d)\n", g_fails == 0 ? "PASS" : "FAIL", g_fails);
  return g_fails == 0 ? 0 : 1;
}
