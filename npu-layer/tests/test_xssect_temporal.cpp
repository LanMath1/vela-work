#include <cassert>
#include <cstdio>
#include <vector>
#include <cstdint>
#include <string>

// Host regression test mirroring VELA-XSSECT live-switch invariant in vela_npusr_layer.cpp:
// Fused temporal unpack descriptors (dsUnpackTempTmp / dsUnpackTempDir / dsUnpackTempSsaa)
// MUST be allocated whenever hasNpuPipe && (isD2s2 || isD2s3), even when needLegacy is also
// true (e.g., srModel == "enhance" or is900SsaaCapable), so live switches from Light (enhance)
// back to Balanced/Quality (cunny/cunny_hq) never bind a VK_NULL_HANDLE descriptor set.

struct MockSwapState {
  bool hasNpuPipe = false;
  bool isD2s2 = false;
  bool isD2s3 = false;
  bool is900SsaaCapable = false;
  bool canDirectUnpack = true;
  bool temporalInited = false;
  bool temporalEnabled = false;
  bool hasLegacySrCur = false;
  uint64_t pUnpackTempD2s2[2] = {};
  uint64_t pUnpackTempD2s3[2] = {};
  uint64_t dsUnpackTempTmp[2][2][2][2][2] = {};
  uint64_t dsUnpackTempSsaa[2][2][2][2][2] = {};
  std::vector<uint64_t> dsUnpackTempDir[2][2][2][2];
  std::vector<uint64_t> dsEnhanceToSrCur;
  uint64_t ssaaView[2] = {};
  const char* srModel = "cunny";
};

static bool fusedTemporalDsReady(const MockSwapState* s) {
  if (!s || !s->temporalInited) return false;
  if (!s->hasNpuPipe || (!s->isD2s2 && !s->isD2s3)) return true;
  uint64_t pipe = s->isD2s3 ? s->pUnpackTempD2s3[0] : s->pUnpackTempD2s2[0];
  if (pipe == 0) return false;
  if (s->is900SsaaCapable && s->ssaaView[0] != 0 && s->dsUnpackTempSsaa[0][0][0][0][0] == 0) {
    return false;
  }
  if (s->canDirectUnpack) {
    return !s->dsUnpackTempDir[0][0][0][0].empty() && s->dsUnpackTempDir[0][0][0][0][0] != 0;
  }
  return s->dsUnpackTempTmp[0][0][0][0][0] != 0;
}

static void initTemporalModel(MockSwapState* s, uint32_t nReal, uint32_t nVirt) {
  bool isEnh = std::string(s->srModel) == "enhance";
  bool needLegacy = (!s->isD2s2 && !s->isD2s3) || (!s->hasNpuPipe) || isEnh || s->is900SsaaCapable;
  if (needLegacy) {
    s->hasLegacySrCur = true;
    s->dsEnhanceToSrCur.assign(nVirt, 0xE001ULL);
  }
  if (s->isD2s2) s->pUnpackTempD2s2[0] = 0xD252ULL;
  if (s->isD2s3) s->pUnpackTempD2s3[0] = 0xD253ULL;
  // Fixed invariant: gated on (hasNpuPipe && (isD2s2 || isD2s3)), NOT !needLegacy
  if (s->hasNpuPipe && (s->isD2s2 || s->isD2s3)) {
    if (!s->canDirectUnpack) {
      s->dsUnpackTempTmp[0][0][0][0][0] = 0xF001ULL;
    } else {
      s->dsUnpackTempDir[0][0][0][0].assign(nReal, 0xF002ULL);
    }
    if (s->is900SsaaCapable && s->ssaaView[0] != 0) {
      s->dsUnpackTempSsaa[0][0][0][0][0] = 0xF003ULL;
    }
  }
  s->temporalInited = true;
}

int main() {
  // Case 1: Start in cunny (d2s2) -> switch to enhance (triggers reinit with srModel="enhance")
  // -> switch back to cunny (SameActive / same netIn -> must keep fused temporal descriptors ready!)
  MockSwapState s{};
  s.hasNpuPipe = true;
  s.isD2s2 = true;
  s.canDirectUnpack = true;
  s.temporalEnabled = true;
  s.srModel = "enhance";
  initTemporalModel(&s, 3, 3);
  assert(s.hasLegacySrCur);
  assert(!s.dsEnhanceToSrCur.empty());
  s.srModel = "cunny";
  assert(fusedTemporalDsReady(&s) && "VELA-XSSECT: fused descriptors must be ready after enhance -> cunny");

  // Case 2: 900p SSAA (is900SsaaCapable -> needLegacy=true AND isD2s3=true)
  MockSwapState s900{};
  s900.hasNpuPipe = true;
  s900.isD2s3 = true;
  s900.is900SsaaCapable = true;
  s900.ssaaView[0] = 0xAA01ULL;
  s900.temporalEnabled = true;
  s900.srModel = "cunny";
  initTemporalModel(&s900, 3, 3);
  assert(fusedTemporalDsReady(&s900) && "900p SSAA fused unpack temp descriptor must be allocated");

  // Case 3: Missing descriptor detection
  MockSwapState broken{};
  broken.temporalInited = true;
  broken.hasNpuPipe = true;
  broken.isD2s2 = true;
  broken.canDirectUnpack = true;
  broken.pUnpackTempD2s2[0] = 0xD252ULL;
  assert(!fusedTemporalDsReady(&broken) && "must catch empty dsUnpackTempDir before vkCmdBindDescriptorSets");

  std::printf("test_xssect_temporal: 3 checks OK\n");
  return 0;
}
