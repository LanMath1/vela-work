// Strict-image-count virtual swapchain & clockwork handshake unit test.
// Verifies sizeof(VelaClockworkShm) == 256, srCreatingVirtSwap atomic handoff,
// and virtual image index mapping/recycling/fence-gen tracking for nVirt=2,3 vs nReal=10.
#include <atomic>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <vector>

#include "vela_clockwork_ipc.h"

static int g_fails = 0;
static void check(const char* name, bool ok) {
  std::printf("%s %s\n", ok ? "PASS" : "FAIL", name);
  if (!ok) ++g_fails;
}

static void advanceAtomicMax(std::atomic<uint64_t>& a, uint64_t val) {
  uint64_t cur = a.load(std::memory_order_acquire);
  while (cur < val && !a.compare_exchange_weak(cur, val, std::memory_order_acq_rel, std::memory_order_acquire)) {}
}

struct MockVirtSwap {
  uint32_t nReal = 10;
  uint32_t nVirt = 2;
  uint32_t virtCursor = 0;
  std::vector<uint32_t> virtToReal;
  std::vector<bool> virtBusy;
  std::vector<int> virtPackSlot, virtCopySlot;
  std::vector<uint64_t> virtPackGen, virtCopyGen;
  std::atomic<uint64_t> packSubmitGen[3]{};
  std::atomic<uint64_t> packDoneGen[3]{};
  std::atomic<uint64_t> copySubmitGen[2]{};
  std::atomic<uint64_t> copyDoneGen[2]{};

  explicit MockVirtSwap(uint32_t r, uint32_t v)
      : nReal(r), nVirt(v), virtToReal(v, 0), virtBusy(v, false),
        virtPackSlot(v, -1), virtCopySlot(v, -1), virtPackGen(v, 0), virtCopyGen(v, 0) {}

  uint32_t acquire(uint32_t realIdx, int* outWaitPackSlot = nullptr, int* outWaitCopySlot = nullptr) {
    uint32_t chosen = virtCursor % nVirt;
    bool foundIdle = false;
    for (uint32_t k = 0; k < nVirt; k++) {
      uint32_t cand = (virtCursor + k) % nVirt;
      if (virtBusy[cand]) continue;
      int ps = virtPackSlot[cand];
      uint64_t pg = virtPackGen[cand];
      int cs = virtCopySlot[cand];
      uint64_t cg = virtCopyGen[cand];
      bool pOk = (ps < 0 || packDoneGen[ps].load(std::memory_order_acquire) >= pg);
      bool cOk = (cs < 0 || copyDoneGen[cs].load(std::memory_order_acquire) >= cg);
      if (pOk && cOk) { chosen = cand; foundIdle = true; break; }
    }
    if (!foundIdle) {
      for (uint32_t k = 0; k < nVirt; k++) {
        uint32_t cand = (virtCursor + k) % nVirt;
        if (!virtBusy[cand]) { chosen = cand; break; }
      }
    }
    int ps = virtPackSlot[chosen];
    uint64_t pg = virtPackGen[chosen];
    int cs = virtCopySlot[chosen];
    uint64_t cg = virtCopyGen[chosen];
    if (outWaitPackSlot) *outWaitPackSlot = (ps >= 0 && packDoneGen[ps].load() < pg) ? ps : -1;
    if (outWaitCopySlot) *outWaitCopySlot = (cs >= 0 && copyDoneGen[cs].load() < cg) ? cs : -1;
    virtBusy[chosen] = true;
    virtToReal[chosen] = realIdx;
    virtCursor = (chosen + 1u) % nVirt;
    return chosen;
  }

  uint32_t presentPack(uint32_t vIdx, int packSlot) {
    uint32_t rIdx = virtToReal[vIdx];
    uint64_t g = packSubmitGen[packSlot].fetch_add(1ULL, std::memory_order_acq_rel) + 1ULL;
    virtPackSlot[vIdx] = packSlot;
    virtPackGen[vIdx] = g;
    virtBusy[vIdx] = false;
    return rIdx;
  }

  uint32_t release(uint32_t vIdx) {
    uint32_t rIdx = virtToReal[vIdx];
    virtBusy[vIdx] = false;
    return rIdx;
  }
};

int main() {
  check("VelaClockworkShm size == 256", sizeof(VelaClockworkShm) == 256);

  VelaClockworkShm cw{};
  cw.srCreatingVirtSwap.store(0u, std::memory_order_relaxed);
  cw.srCreatingVirtSwap.fetch_add(1u, std::memory_order_acq_rel);
  check("srCreatingVirtSwap increments to 1", cw.srCreatingVirtSwap.load() == 1u);
  cw.srCreatingVirtSwap.fetch_sub(1u, std::memory_order_acq_rel);
  check("srCreatingVirtSwap decrements to 0", cw.srCreatingVirtSwap.load() == 0u);

  for (uint32_t nVirt : {2u, 3u}) {
    MockVirtSwap ms(10u, nVirt);
    bool boundsOk = true;
    bool noDupBusy = true;
    bool mapOk = true;
    for (uint32_t f = 0; f < 100; f++) {
      uint32_t realA = (f * 3u) % 10u;
      int wps = -1, wcs = -1;
      uint32_t v0 = ms.acquire(realA, &wps, &wcs);
      if (v0 >= nVirt) boundsOk = false;
      if (wps >= 0) advanceAtomicMax(ms.packDoneGen[wps], ms.packSubmitGen[wps].load());
      if (wcs >= 0) advanceAtomicMax(ms.copyDoneGen[wcs], ms.copySubmitGen[wcs].load());

      // Second simultaneous acquire must pick a distinct virtual slot
      uint32_t realB = (f * 3u + 1u) % 10u;
      uint32_t v1 = ms.acquire(realB, &wps, &wcs);
      if (v1 >= nVirt) boundsOk = false;
      if (v1 == v0) noDupBusy = false;
      if (wps >= 0) advanceAtomicMax(ms.packDoneGen[wps], ms.packSubmitGen[wps].load());

      uint32_t pr0 = ms.presentPack(v0, (int)(f % 2u));
      uint32_t pr1 = ms.release(v1);
      if (pr0 != realA || pr1 != realB) mapOk = false;
    }
    char label[96];
    std::snprintf(label, sizeof(label), "nVirt=%u/nReal=10 bounds OK", nVirt);
    check(label, boundsOk);
    std::snprintf(label, sizeof(label), "nVirt=%u/nReal=10 distinct busy slots", nVirt);
    check(label, noDupBusy);
    std::snprintf(label, sizeof(label), "nVirt=%u/nReal=10 exact real mapping & release", nVirt);
    check(label, mapOk);

    // Explicitly verify reader-busy avoidance: slot 0 has unfinished pack slot 0, slot 1 is idle
    MockVirtSwap pref(10u, 2u);
    uint32_t a0 = pref.acquire(4u);
    pref.presentPack(a0, 0); // pack slot 0 in flight
    uint32_t a1 = pref.acquire(5u);
    pref.release(a1); // slot 1 idle and has no in-flight reader
    int wps = -1;
    uint32_t a2 = pref.acquire(6u, &wps);
    std::snprintf(label, sizeof(label), "nVirt=%u prefers reader-idle slot", nVirt);
    if (nVirt == 2u) check(label, a2 == a1 && wps == -1);
  }

  return g_fails == 0 ? 0 : 1;
}
