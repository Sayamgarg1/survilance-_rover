# SmartElex Tire, Zero-Lag Vision & Hardware Controller

A complete autonomous rover and web controller stack combining:
- **Rust Core Server** (Port `8080`): Ultra-low-latency web dashboard, proxy routing, and Arduino Uno serial motor driver.
- **Python Zero-Lag Vision & Hardware Service** (Port `8088`): Decoupled RTSP camera ingestion (PyAV + simplejpeg), `lgpio` Siren Relay controller, and HC-SR04 Ultrasonic proximity radar.

---

## 🌟 System Architecture

```
[Smartphone / PC Web Browser]
       │  (WiFi / Localhost HTTP & Fast Image Swapping < 30ms)
       ▼
[Rust Web Core: tire_controller] (Port 8080)
  ├── Serves Web HUD (HTML/CSS/JS)
  ├── Controls Arduino Uno (/dev/ttyUSB0) at 115200 baud
  └── Reverse-proxies /api/camera, /api/siren, /api/ultrasonic
       │
       ▼
[Python Hardware Service: rpi_hardware.py] (Port 8088)
  ├── Decoupled RTSP Camera Ingestion (Zero-Lag Frame Buffer)
  │     ├── Channel 0: 2304x1296 (2K High Definition)
  │     └── Channel 1: 640x360 (Ultra-Fast 60FPS Low-Latency)
  ├── Siren Hardware Relay via direct `lgpio` gpiochip0
  │     └── Pins: BCM 10, BCM 14, BCM 15 (Active-LOW / Active-HIGH)
  └── HC-SR04 Ultrasonic Distance Radar
        └── Pins: TRIG=BCM 23, ECHO=BCM 24 (Auto-Brake < 20cm)
```

---

## 🚀 Quick Start

Run both services with the unified startup script:
```bash
cd /home/sayamgarg/Desktop/tire
./run.sh
```

### Accessing the Controller:
- **Local Machine**: [http://localhost:8080](http://localhost:8080)
- **On Phone / Tablet / WiFi**: `http://<raspberry-pi-ip>:8080` (e.g. `http://10.174.197.123:8080`)

---

## 🎥 Zero-Lag RTSP Camera Vision

### Stream Configurations:
* **Camera Base IP**: `10.174.197.94:5543`
* **Username**: `admin`
* **Password**: `saksham929`
* **Channel 0 (2K HD)**: `rtsp://admin:saksham929@10.174.197.94:5543/live/channel0`
* **Channel 1 (Fast 60FPS)**: `rtsp://admin:saksham929@10.174.197.94:5543/live/channel1`

### Eliminating Camera Lag:
1. **Decoupled 2-Stage Pipeline**:
   - `_capture_worker` thread continuously decodes H.264 packets at native camera speed with `nobuffer`, `flags=low_delay`, and `max_delay=0`.
   - `_encode_worker` thread grabs ONLY the instantaneous freshest frame and compresses it with `simplejpeg` (fast DCT, 4:2:0 subsampling). If encoding is active, older frames are dropped immediately with **zero accumulation lag**.
2. **Web Image-Mode Streaming**:
   - Instead of browser-buffered MJPEG streams that drift seconds behind real-time, the web interface uses continuous asynchronous `Blob ObjectURL` swaps via `requestAnimationFrame`.
   - Result: Instantaneous display latency ($< 30\text{ ms}$ on CH1, $< 100\text{ ms}$ on CH0) with zero memory leaks.

---

## 🚨 Buzzer / Siren Controller (Pins 10, 14, 15, 18, 22)

* **Direct `lgpio` controller**: Directly opens `gpiochip0` on Raspberry Pi 4B and claims output lines.
* **Multi-Pin Support & Auto-Silence**:
  * **BCM 10** (Physical Pin 19) — *Recommended clean GPIO*
  * **BCM 14** (Physical Pin 8)
  * **BCM 15** (Physical Pin 10)
  * **BCM 18** (Physical Pin 12)
  * **BCM 22** (Physical Pin 15)
  * All pins trigger simultaneously and are held strictly at **0V (LOW)** when idle or shut down, eliminating any ghost beeping or buzzing when everything is off.
* **Proximity Radar Auto-Beep (< 30cm)**:
  * When an object or obstacle comes within **30 cm** of the HC-SR04 ultrasonic sensor, the buzzer automatically beeps warning cadences (and beeps faster at < 15 cm).
  * As soon as the obstacle is cleared (> 30 cm) or services are stopped, the buzzer is completely silent.
* **Polarity Toggle**:
  * Default is **Active-HIGH (3.3V = Beep, 0V = Silent)** for standard buzzers and active modules.
  * Toggleable to **Active-LOW (0V)** for inverted optocoupler relays via HUD or API.
* **Test Pulse**:
  * Click **"TEST BUZZER PULSE (2.5s)"** or press **[P]** on the keyboard for a 2.5-second pulse.

---

## 📡 HC-SR04 Ultrasonic Distance Radar

* **Pins**: TRIG on **BCM 23** (Pin 16), ECHO on **BCM 24** (Pin 18).
* **Live Telemetry**: Real-time readout in centimeters and inches with a dynamic color-coded proximity bar.
* **Camera HUD Overlay**: Distance displayed directly in the live camera viewport.
* **Proximity Radar & Obstacle Auto-Brake**:
  * **< 30 cm**: Triggers automated proximity buzzer beeps and halts rover forward movement.
  * **30 - 60 cm**: Caution obstacle warning in HUD.
  * **> 60 cm**: Path clear.

---

## 🔌 Complete Raspberry Pi 40-Pin Wiring Map

| Header Pin | Function / BCM | Connected Device | Notes |
| :--- | :--- | :--- | :--- |
| **Pin 2 or 4** | 5V Power | Relay / Buzzer VCC & HC-SR04 VCC | 5V DC Power |
| **Pin 6, 9, 14, 20** | Ground (GND) | Relay / Buzzer GND & HC-SR04 GND | Common Logic Ground |
| **Pin 19 (Recommended)** | BCM 10 | Buzzer / Siren Signal | Clean SPI MOSI pin, no UART conflict |
| **Pin 12** | BCM 18 | Buzzer / Siren Signal | Secondary buzzer pin |
| **Pin 15** | BCM 22 | Buzzer / Siren Signal | Header Pin 15 compatibility |
| **Pin 8** | BCM 14 | Buzzer / Siren Signal | Header Pin 8 compatibility |
| **Pin 10** | BCM 15 | Buzzer / Siren Signal | Header Pin 10 compatibility |
| **Pin 16** | BCM 23 | HC-SR04 TRIG | 10µs ultrasonic trigger pulse |
| **Pin 18** | BCM 24 | HC-SR04 ECHO | Echo receive (via 1k/2k resistor divider) |

---

## ⌨️ Dashboard Hotkeys & Controls

* **[W]** / **[↑]**: Drive Forward
* **[S]** / **[↓]**: Drive Backward
* **[A]** / **[←]**: Turn Left
* **[D]** / **[→]**: Turn Right
* **[Space]**: Emergency Stop
* **[P]**: Pulse Siren (2.5 seconds)
* **[C]**: Switch Camera Channel (CH0 HD ↔ CH1 Fast)

---

## 🚀 Quick Start

### 1. Launch the Rust Web Controller
The Rust release binary is compiled and ready:
```bash
cd /home/sayamgarg/Desktop/tire
./run.sh
```

### 2. Open the Web Controller Interface
- **On this machine:** Open [http://localhost:8080](http://localhost:8080) in your browser.
- **On your smartphone / tablet on the same WiFi:** Open `http://<your-ip>:8080` (e.g., `http://10.174.197.123:8080`).

---

## 🎛️ Controller Features

1. **Hardware Driver Modes (Switchable on the fly)**:
   - **Mode 1: Standard SmartElex (PWM: 9, DIR: 8)**: `DIR` pin HIGH = Forward, LOW = Backward.
   - **Mode 2: Inverted DIR (PWM: 9, DIR: 8)**: `DIR` pin LOW = Forward, HIGH = Backward (Matches SmartElex hardware manual specification). **Select this if backward was not turning!**
   - **Mode 3: Swapped Pins (Pin 8 = PWM, Pin 9 = DIR)**: Fixes reversed wire connections.
   - **Mode 4: H-Bridge / L298N Mode (IN1 & IN2)**: Drives Pin 8 as IN1 and Pin 9 as IN2.
   - **Mode 5: SmartElex 10D Uno Shield (Pins 4, 5, 6, 7)**: For stacked shields.
   - **Mode 6: SmartElex 10D Shield Inverted**.
   - **Mode 7: Universal Combo**: Simultaneously drives Pins 8/9 AND Pins 4/5.
2. **Dual Control Modes**:
   - **Hold-to-Move (Default)**: Motors run only while you press/touch the button and immediately halt on release.
   - **Toggle / Latch**: Click once to drive continuously, click STOP or press Space to halt.
3. **Keyboard Navigation**:
   - `W` or `Up Arrow` : Forward
   - `S` or `Down Arrow` : Backward
   - `A` or `Left Arrow` : Turn Left
   - `D` or `Right Arrow` : Turn Right
   - `Spacebar` : Emergency Stop
4. **Smooth Virtual Touch Joystick**:
   - Drag the puck in any direction for touch screen steering on mobile phones.
5. **Dynamic Speed Control**:
   - Live slider from 50 to 255 PWM with quick presets (Crawl: 100, Cruise: 180, Turbo: 255).
6. **Fail-Safe Watchdog Protection**:
   - Both the Rust backend and the Arduino firmware run a safety watchdog. If connection is lost or client becomes inactive for >1 second, the motors immediately cut power.

---

## 🔌 Hardware Wiring Guide

### Option A: SmartElex 10D / 15D / 30D Motor Driver (PWM + DIR Mode - Default)

Set driver DIP switches / jumpers to **PWM Mode**.

| SmartElex Pin | Arduino Uno Pin | Description |
| :--- | :--- | :--- |
| **PWM1** | **Pin 9** (PWM) | Motor 1 Speed (0–255) |
| **DIR1** | **Pin 8** (Digital) | Motor 1 Direction (HIGH/LOW) |
| **PWM2** | **Pin 10** (PWM) | Motor 2 Speed (for dual tires/differential drive) |
| **DIR2** | **Pin 11** (Digital) | Motor 2 Direction |
| **GND** | **GND** | **Crucial:** Common logic ground |
| **VIN / BATT+** | External Battery (+12V) | Power supply for motors |
| **GND (Power)** | External Battery (GND) | Negative battery terminal |

---

### Option B: SmartElex L298N Shield / Dual H-Bridge

To switch the firmware to L298N mode, open `arduino/arduino_motor_controller.ino` and set:
```cpp
#define ACTIVE_DRIVER DRIVER_MODE_L298N
```
Then reflash using `./flash_arduino.sh`.

| Shield Pin | Arduino Uno Pin | Description |
| :--- | :--- | :--- |
| **ENA** | **Pin 9** (PWM) | Motor A Speed Enable |
| **IN1** | **Pin 8** (Digital) | Motor A Direction 1 |
| **IN2** | **Pin 7** (Digital) | Motor A Direction 2 |
| **ENB** | **Pin 10** (PWM) | Motor B Speed Enable |
| **IN3** | **Pin 6** (Digital) | Motor B Direction 1 |
| **IN4** | **Pin 5** (Digital) | Motor B Direction 2 |

---

## ⚡ Serial Command Protocol (115200 Baud)

| Command | Action | Example Arduino Response |
| :--- | :--- | :--- |
| `F [speed]` | Drive Forward | `{"ack":"FORWARD","speed":200}` |
| `B [speed]` | Drive Backward | `{"ack":"BACKWARD","speed":200}` |
| `L [speed]` | Turn Left | `{"ack":"LEFT","speed":200}` |
| `R [speed]` | Turn Right | `{"ack":"RIGHT","speed":200}` |
| `S` | Emergency Stop | `{"ack":"STOP"}` |
| `V <speed>` | Set Speed (0–255) | `{"ack":"SET_SPEED","speed":180}` |
| `P` | Ping / Telemetry | `{"ack":"PONG","moving":false,"speed":180}` |

---

## 🛠️ Flashing Arduino Firmware

If you modify `arduino/arduino_motor_controller.ino`, reflash it anytime with:
```bash
./flash_arduino.sh /dev/ttyUSB0
```
