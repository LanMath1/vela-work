#pragma once
/* Lock-free per-process shared clockwork coordinator between VK_LAYER_VELA_npusr and
 * VK_LAYER_VELA_npufg (loaded RTLD_LOCAL inside the same process). Zero external deps. */
#include <atomic>
#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <dirent.h>
#include <fcntl.h>
#include <linux/futex.h>
#include <sched.h>
#include <signal.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

static constexpr uint32_t VELA_CW_MAGIC = 0x31574356u; // "VCW1"
static constexpr uint32_t VELA_CW_VER   = 1u;

struct alignas(64) VelaClockworkShm {
  // ---- Cacheline 0: Session ownership & lifecycle ----
  uint32_t magic;
  uint32_t ready;                  // 0=initing, 2=initialized (release store last)
  uint32_t version;
  uint32_t ownerPid;
  uint64_t ownerStartTicks;
  std::atomic<uint32_t> attachedRefs;
  uint32_t useFileFallback;
  std::atomic<uint64_t> srSwapchainHandle;
  std::atomic<uint64_t> fgSwapchainHandle;
  std::atomic<uint64_t> fgEpoch;

  // ---- Cacheline 1: FG -> SR clockwork phase futexes ----
  std::atomic<uint64_t> fgPresentSeq;       // +1 at entry of npufg::vl_QueuePresent
  std::atomic<uint64_t> fgPackSubmittedSeq; // >=target once cbPack_fg submitted (or early return)
  std::atomic<uint64_t> fgNpuDoneSeq;       // >=target once NPU_FG completes (or bypass/skip)
  std::atomic<uint32_t> fgPresentFutex;
  std::atomic<uint32_t> fgPackFutex;
  std::atomic<uint32_t> fgNpuFutex;
  std::atomic<uint32_t> fgRecreatePending;  // 1 when npufg intentionally returns OUT_OF_DATE
  std::atomic<uint32_t> srRecreatePending;  // 1 when npusr intentionally returns OUT_OF_DATE
  uint8_t pad1[20];

  // ---- Cacheline 2: FG live telemetry & mode ----
  std::atomic<uint32_t> fgPresent;
  std::atomic<uint32_t> fgActiveNow;        // 1 iff s->active && !teardown
  std::atomic<uint32_t> fgBypassNow;        // 1 iff lowFpsBypass || nearTargetNative || passthrough
  std::atomic<uint32_t> fgLatencyMode;      // 0=microlag, 1=zerolag, 2=buffered
  std::atomic<uint32_t> fgMult;             // 2, 3, 4
  std::atomic<uint32_t> fgQualityTier;      // 0=fast, 1=quality, 2=ultra, 3=stacked224
  std::atomic<uint32_t> fgUse1Frame;        // 1=1F, 0=2F
  std::atomic<uint32_t> fgEmaNpuUs;
  std::atomic<uint32_t> fgEmaFrameUs;
  std::atomic<uint32_t> fgEmaWarpUs;
  std::atomic<uint32_t> fgEmaPackUs;
  uint8_t pad2[20];

  // ---- Cacheline 3: SR live telemetry & flow isolation ----
  std::atomic<uint32_t> srPresent;
  std::atomic<uint32_t> srActiveNow;        // 1 iff s->active && enabled
  std::atomic<uint32_t> srUsingNpu;         // 1 iff executing HTP SR graph; 0 iff OFF or 0ms GPU enhance/EWA
  std::atomic<uint32_t> srTemporalOn;
  std::atomic<int32_t>  srFlowWorkerTid;    // kernel TID of npusr flowWorker
  std::atomic<uint32_t> srFlowTier;         // 0=480p HQ, 1=240p Fast, 3=Off
  std::atomic<uint32_t> srInW;
  std::atomic<uint32_t> srInH;
  std::atomic<uint32_t> srOutW;
  std::atomic<uint32_t> srOutH;
  std::atomic<uint32_t> srEmaNpuUs;
  std::atomic<uint32_t> srEmaGpuUs;
  std::atomic<uint32_t> srUnpackUs;
  std::atomic<uint32_t> srAutoBudget;
  std::atomic<uint32_t> srCreatingVirtSwap; // >0 while npusr is creating an upscaled virtualized swapchain
  uint8_t pad3[4];
};

static_assert(sizeof(VelaClockworkShm) == 256, "VelaClockworkShm size must match 4 cachelines");

static inline uint64_t cwNowNs() {
  struct timespec ts {};
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

static inline uint64_t cwReadProcStartTicks(pid_t pid) {
  char path[64];
  snprintf(path, sizeof(path), "/proc/%d/stat", (int)pid);
  FILE* f = fopen(path, "r");
  if (!f) return 0ULL;
  char buf[1024]{};
  size_t n = fread(buf, 1, sizeof(buf) - 1, f);
  fclose(f);
  if (n == 0) return 0ULL;
  buf[n] = '\0';
  char* rp = strrchr(buf, ')');
  if (!rp) return 0ULL;
  // Field 2 is ')'. Fields 3..22 follow; start_time is index 22 (20th token after ')').
  char* p = rp + 1;
  uint64_t st = 0;
  for (int idx = 3; idx <= 22; idx++) {
    while (*p == ' ' || *p == '\t') p++;
    if (!*p) return 0ULL;
    if (idx == 22) {
      st = strtoull(p, nullptr, 10);
      break;
    }
    while (*p && *p != ' ' && *p != '\t') p++;
  }
  return st;
}

static inline void cwMakeShmName(uid_t uid, pid_t pid, uint64_t startTicks, char* shmOut, size_t shmCap,
                                 char* fileOut, size_t fileCap) {
  snprintf(shmOut, shmCap, "/vela-cw-%u-%d-%llu", (unsigned)uid, (int)pid, (unsigned long long)startTicks);
#ifdef __ANDROID__
  snprintf(fileOut, fileCap, "/data/waydroid_tmp/vela-npu/cw-%u-%d-%llu.shm", (unsigned)uid, (int)pid, (unsigned long long)startTicks);
#else
  snprintf(fileOut, fileCap, "/tmp/vela-live/cw-%u-%d-%llu.shm", (unsigned)uid, (int)pid, (unsigned long long)startTicks);
#endif
}

static inline void cwPruneStaleShm(uid_t uid) {
#ifdef __ANDROID__
  (void)uid;
  return;
#else
  char pfx[48];
  snprintf(pfx, sizeof(pfx), "vela-cw-%u-", (unsigned)uid);
  size_t pfxLen = strlen(pfx);
  DIR* d = opendir("/dev/shm");
  if (d) {
    struct dirent* ent = nullptr;
    while ((ent = readdir(d)) != nullptr) {
      if (strncmp(ent->d_name, pfx, pfxLen) != 0) continue;
      int pid = 0;
      unsigned long long st = 0;
      if (sscanf(ent->d_name + pfxLen, "%d-%llu", &pid, &st) == 2 && pid > 0) {
        bool dead = (kill((pid_t)pid, 0) == -1 && errno == ESRCH);
        if (!dead && st != 0ULL) {
          uint64_t curSt = cwReadProcStartTicks((pid_t)pid);
          if (curSt == 0ULL || curSt != st) dead = true;
        }
        if (dead) {
          char unl[128];
          snprintf(unl, sizeof(unl), "/%s", ent->d_name);
          shm_unlink(unl);
        }
      }
    }
    closedir(d);
  }
#endif
}

static inline void cwFutexWakeAll(std::atomic<uint32_t>& word) {
  syscall(SYS_futex, reinterpret_cast<uint32_t*>(&word), FUTEX_WAKE_PRIVATE, INT32_MAX, nullptr, nullptr, 0);
}

static inline void cwAdvanceMax(std::atomic<uint64_t>& seq, std::atomic<uint32_t>& futexWord, uint64_t val) {
  uint64_t cur = seq.load(std::memory_order_acquire);
  while (cur < val && !seq.compare_exchange_weak(cur, val, std::memory_order_acq_rel, std::memory_order_acquire)) {}
  uint32_t v32 = (uint32_t)val;
  uint32_t c32 = futexWord.load(std::memory_order_acquire);
  if (c32 != v32) {
    futexWord.store(v32, std::memory_order_release);
    cwFutexWakeAll(futexWord);
  }
}

template <typename Pred>
static inline bool cwFutexWaitDeadline(std::atomic<uint64_t>& seq64, std::atomic<uint32_t>& futexWord,
                                       uint64_t targetSeq, uint64_t deadlineNs, Pred&& earlyBail) {
  while (true) {
    if (seq64.load(std::memory_order_acquire) >= targetSeq) return true;
    if (earlyBail()) return false;
    uint64_t now = cwNowNs();
    if (now >= deadlineNs) return (seq64.load(std::memory_order_acquire) >= targetSeq);
    uint64_t remNs = deadlineNs - now;
    if (remNs > 20000000ULL) remNs = 20000000ULL;
    uint32_t cur32 = futexWord.load(std::memory_order_acquire);
    if (seq64.load(std::memory_order_acquire) >= targetSeq) return true;
    if (earlyBail()) return false;
    struct timespec ts {};
    ts.tv_sec = (time_t)(remNs / 1000000000ULL);
    ts.tv_nsec = (long)(remNs % 1000000000ULL);
    syscall(SYS_futex, reinterpret_cast<uint32_t*>(&futexWord), FUTEX_WAIT_PRIVATE, cur32, &ts, nullptr, 0);
  }
}

static inline VelaClockworkShm* cwAttachOrCreate(bool* outIsFallback = nullptr) {
  uid_t uid = getuid();
  pid_t pid = getpid();
  uint64_t startTicks = cwReadProcStartTicks(pid);
  char shmName[128]{}, filePath[128]{};
  cwMakeShmName(uid, pid, startTicks, shmName, sizeof(shmName), filePath, sizeof(filePath));

  auto openChannel = [&](bool useFile, int flags) -> int {
#ifdef __ANDROID__
    (void)useFile;
    mkdir("/data/waydroid_tmp/vela-npu", 0777);
    return open(filePath, flags | O_CLOEXEC, 0600);
#else
    if (!useFile) return shm_open(shmName, flags, 0600);
    mkdir("/tmp/vela-live", 0755);
    return open(filePath, flags | O_CLOEXEC, 0600);
#endif
  };

#ifdef __ANDROID__
  for (int useFile = 1; useFile <= 1; useFile++) {
#else
  for (int useFile = 0; useFile <= 1; useFile++) {
#endif
    if (useFile == 0) cwPruneStaleShm(uid);
    for (int attempt = 0; attempt < 3; attempt++) {
      int fd = openChannel(useFile != 0, O_CREAT | O_EXCL | O_RDWR);
      if (fd >= 0) {
        int tr = 0;
        do { tr = ftruncate(fd, (off_t)sizeof(VelaClockworkShm)); } while (tr < 0 && errno == EINTR);
        if (tr < 0) {
          close(fd);
#ifndef __ANDROID__
          if (!useFile) shm_unlink(shmName);
          else
#endif
          unlink(filePath);
          return nullptr;
        }
        void* p = mmap(nullptr, sizeof(VelaClockworkShm), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
        close(fd);
        if (p == MAP_FAILED) {
#ifndef __ANDROID__
          if (!useFile) shm_unlink(shmName);
          else
#endif
          unlink(filePath);
          return nullptr;
        }
        memset(p, 0, sizeof(VelaClockworkShm));
        auto* shm = reinterpret_cast<VelaClockworkShm*>(p);
        shm->version = VELA_CW_VER;
        shm->ownerPid = (uint32_t)pid;
        shm->ownerStartTicks = startTicks;
        shm->useFileFallback = (uint32_t)useFile;
        shm->attachedRefs.store(1u, std::memory_order_relaxed);
        __atomic_store_n(&shm->ready, 2u, __ATOMIC_RELEASE);
        __atomic_store_n(&shm->magic, VELA_CW_MAGIC, __ATOMIC_RELEASE);
        if (outIsFallback) *outIsFallback = (useFile != 0);
        return shm;
      }
      if (errno == EEXIST) {
        int efd = openChannel(useFile != 0, O_RDWR);
        if (efd < 0) {
          if (errno == ENOENT) { usleep(20); continue; }
          break;
        }
        // Wait for ftruncate to commit backing pages before mmap (prevents ARM64 SIGBUS).
        struct stat st {};
        bool sizeOk = false;
        for (int w = 0; w < 500; w++) {
          if (fstat(efd, &st) == 0 && (size_t)st.st_size >= sizeof(VelaClockworkShm)) { sizeOk = true; break; }
          usleep(20);
        }
        if (!sizeOk) { close(efd); return nullptr; }
        void* p = mmap(nullptr, sizeof(VelaClockworkShm), PROT_READ | PROT_WRITE, MAP_SHARED, efd, 0);
        close(efd);
        if (p == MAP_FAILED) return nullptr;
        auto* shm = reinterpret_cast<VelaClockworkShm*>(p);
        bool initOk = false;
        for (int w = 0; w < 500; w++) {
          uint32_t mg = __atomic_load_n(&shm->magic, __ATOMIC_ACQUIRE);
          uint32_t rd = __atomic_load_n(&shm->ready, __ATOMIC_ACQUIRE);
          if (mg == VELA_CW_MAGIC && rd == 2u) { initOk = true; break; }
          usleep(20);
        }
        if (!initOk) { munmap(p, sizeof(VelaClockworkShm)); return nullptr; }
        shm->attachedRefs.fetch_add(1u, std::memory_order_acq_rel);
        if (outIsFallback) *outIsFallback = (useFile != 0);
        return shm;
      }
      if (useFile == 0 && (errno == EACCES || errno == EROFS || errno == ENOSYS || errno == ENOENT)) {
        break; // fallback to /tmp/vela-live file mmap
      }
      return nullptr;
    }
  }
  return nullptr;
}

static inline void cwDetach(VelaClockworkShm*& shm) {
  if (!shm) return;
  uint32_t useFile = shm->useFileFallback;
  pid_t pid = (pid_t)shm->ownerPid;
  uint64_t st = shm->ownerStartTicks;
  uint32_t prev = shm->attachedRefs.fetch_sub(1u, std::memory_order_acq_rel);
  munmap(shm, sizeof(VelaClockworkShm));
  shm = nullptr;
  if (prev <= 1u) {
    char shmName[128]{}, filePath[128]{};
    cwMakeShmName(getuid(), pid, st, shmName, sizeof(shmName), filePath, sizeof(filePath));
#ifndef __ANDROID__
    if (!useFile) shm_unlink(shmName);
    else
#endif
    unlink(filePath);
  }
}
