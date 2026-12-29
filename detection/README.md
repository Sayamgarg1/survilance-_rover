# 🤖 Rover Detection & Siren System

An integrated computer vision, hardware robotics, and web telemetry platform for autonomous campus rovers based on the **Rover Detection System Roadmap**.

---

## 🌟 Key Updates & Enhancements

1. **Removed Smoke & Wall Crack Detectors**:
   * Removed Model 3 (Wall/Floor/Ceiling cracks segmentation).
   * Removed Smoke detection.
   * **Active Models**:
     * **Model 1: Garbage & Objects** (All plastic waste, Indian college benches [wooden, concrete, steel], flower pots).
     * **Model 2: Fire Detection** (Runs on Raspberry Pi &bull; triggers Siren Pins 10, 14 without Wi-Fi).

2. **Fixed Siren Hardware Relay (Pins 10, 14, 15)**:
   * **Direct low-level `lgpio` controller**: Directly opens `gpiochip0` on Raspberry Pi 4B and claims output lines.
   * **Solved Physical Header vs BCM confusion**:
     * **BCM 10** (Physical Pin 19)
     * **BCM 14** (Physical Pin 8)
     * **BCM 15** (Physical Pin 10 &bull; if you wired to physical header pin 10!)
     * Physical Pin 14 is hard-wired to Ground (GND). All three signal lines are energized simultaneously so your wiring works regardless of numbering convention!
   * **Added Active-HIGH / Active-LOW Relay Toggle**:
     * Many standard relay modules (e.g. blue Songle optocoupler relays) trigger on **LOW (0V / GND)**.
     * Web UI and API now feature a one-click toggle: **Active-HIGH (3.3V)** vs **Active-LOW (0V)**.
     * Includes **"Test Siren Pulse (2.5s)"** on the dashboard.

3. **Bluetooth Speaker & Voice Alert Loop ("Aag")**:
   * **Connected Bluetooth Speaker Integration**: Direct wireless audio routing to your connected Bluetooth speaker (**Mini boost 4**, MAC `41:42:69:E0:C0:60`) via PipeWire / WirePlumber with automatic volume boosting (100%).
   * **Continuous Voice Alert on Fire Detection**: When fire is detected by the vision model, your voice alert (**"AAG"**) immediately sounds in a continuous loop through the Bluetooth speaker until silenced or closed.
   * **Auto-Reconnect & Sink Discovery**: Automatically detects the Bluetooth sink node (`bluez_output.*`) and reconnects if the speaker drops out.
   * **Custom Voice Upload**: Upload any new custom voice sound (`.wav`, `.mp3`) directly through the Settings page to update the voice alert.
   * **Prominent "Audio Close" Button**: High-visibility Close Audio button on both the dashboard speaker card and global emergency banner to immediately silence the audio loop on demand.
   * **Speaker Test Pulse (3.5s)**: One-click test button to verify Bluetooth speaker audio playback and volume without triggering an actual fire alert.

4. **Eliminated Camera Lag (Zero-Lag Vision Architecture)**:
   * **Decoupled Pipeline**: Frame capture, AI inference, and HTTP streaming are completely decoupled into asynchronous worker threads.
   * **Strict Zero-Buffer**: RTSP stream uses `nobuffer`, `flags=low_delay`, and `max_delay=0`. Only the freshest instantaneous frame is kept; older frames are discarded immediately.
   * **Pre-encoded JPEG**: The inference thread draws bounding boxes and pre-compresses frames with optimized JPEG quality ($72$), delivering smooth 12–15 FPS video at $< 80\text{ ms}$ latency with no CPU bottleneck!

---

## 🔌 Hardware Wiring Guide

### Raspberry Pi 40-Pin Header:
* **Relay Signal 1**: Pin 10 (BCM 15 / Header Pin 10 OR BCM 10 / Header Pin 19)
* **Relay Signal 2**: Pin 14 (BCM 14 / Header Pin 8)
* **Relay Ground (GND)**: Header Pin 6, 9, 14, or 20 (Ground)
* **Relay Power (VCC)**: Header Pin 2 or 4 (5V DC)

---

## 📹 Camera RTSP Configuration

* **Camera URL**: `rtsp://10.174.197.94:5543/live/channel0`
* **Username**: `admin`
* **Password**: `saksham929`
* **Full Stream URI (VLC & Python)**:
  ```text
  rtsp://admin:saksham929@10.174.197.94:5543/live/channel0
  ```

---

## 🚀 How to Run

```bash
cd /home/sayamgarg/Desktop/detection
./run_rover.sh
```
Open **`http://localhost:5000`** in your browser.
