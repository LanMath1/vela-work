# Vela Player Guide

Vela improves sharpness, smoothness, and battery life on Snapdragon handhelds by running upscaling and Frame Generation on the NPU when supported.

---

## 1. Built-in Game Upscaler vs Universal Upscaling

Vela has two ways to upscale games:

1. **Built-in Upscaler Replacement (Upscale tab -> Model)**
   - For DirectX 11, DirectX 12, and supported Vulkan games that already have **FSR**, **DLSS**, or **XeSS** in their graphics menu.
   - Leave **Steam Game Resolution** on **Default**.
   - Pick **FSR 4** or **FSR 4 Fast** in Vela, then choose **DLSS** or **FSR** inside the game's graphics settings (Vela can also show DLSS by emulating an NVIDIA card when safe).
   - Quality vs FPS is controlled by the game's own preset (Quality, Balanced, Performance).

2. **Universal Upscaling (for games with no FSR / DLSS / XeSS)**
   - Works on Vulkan and DirectX games (via DXVK / VKD3D) without needing in-game upscaler support.
   - **Light**: Crisp sharpening and anti-aliasing at zero NPU load. Ideal when running at native display resolution (for example, 1080p on a 1080p screen, or 1080p on a 1440p screen).
   - **Balanced**: Fast NPU upscaling, recommended alongside FrameGen.
   - **Quality**: Sharpest NPU upscaling for slower-paced games.

---

## 2. Game Resolution & Vela Input Resolution

- Keep **Steam Resolution Override** on **Default** (Native) so text and HUD elements render cleanly.
- To make Universal Upscaling activate, lower the **in-game display resolution** (e.g., 720p or 540p on a 1080p handheld; 720p, 800p, or 900p on 1440p/1600p/1800p panels; 4:3 resolutions on 4:3 displays like Nova).
- **Games with internal 3D scaling at native window size (for example, Shadow of War or Borderless Unity games):**
  If a game keeps its window at native 1080p and Vela shows **Idle (1080p)** or **Waiting**, pick a **Source Resolution** (540p, 720p, etc.) right inside Vela's Upscale section, or switch to **Light** for native sharpening with zero overhead.
- **High-resolution displays (2560x1440, 2880x1800):**
  When the game is already running at 1080p or 900p on a 1440p/1800p screen with Auto source resolution, Vela automatically uses crisp GPU Light scaling instead of shrinking the image below the game's resolution. Pick a lower Source Resolution in Vela if you want extra GPU FPS via NPU upscaling.

---

## 3. Frame Generation Setup (FrameGen Tab)

- **Steam Frame Limit:** Set Steam's Quick Access -> Performance -> **Frame Rate Limit** to **Off** (or **120 FPS** on a 120 Hz screen). Do **not** cap at 60 FPS in Steam when targeting 120 FPS output.
- **Base FPS Cap:** Use **Base FPS Cap** inside Vela (for example, 30, 40, or 60 FPS) or **Target FPS** to keep frame pacing smooth and avoid extra input lag.
- **Response Mode:**
  - **Fast (~8 ms)**: Good balance for everyday play.
  - **Instant (0 ms)**: Lowest input delay.
  - **Max Smooth**: Steadiest visual pacing.

---

## 4. Understanding NPU Statuses

- **Ready**: Everything is working on the NPU.
- **GPU fallback**: Vela's startup hardware check caught a defect in the console's NPU math unit, so Vela automatically switched FSR 4 to run cleanly on the GPU without corrupted graphics.
- **FG-only (NPU)**: Optional toggle in the **System** tab when NPU upscaling fails the hardware check. FrameGen runs on the NPU (if it passes its own check) while FSR 4 continues running on the GPU.
- **Run FSR 4 on GPU**: Per-game toggle under FSR 4 / FSR 4 Fast if a game already has plenty of GPU headroom and you want the NPU idle or dedicated to FrameGen.
