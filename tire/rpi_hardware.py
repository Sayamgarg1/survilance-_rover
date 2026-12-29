#!/usr/bin/env python3
"""
Zero-Lag Camera RTSP, Siren Relay (lgpio), and Ultrasonic Sensor Service for Raspberry Pi 4B.
"""

import os
import sys
import time
import signal
import threading
import logging
from typing import Optional, Dict, Any

from flask import Flask, Response, jsonify, request
import simplejpeg
import av
import lgpio

# Logging setup
logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("RPiHardware")

# ==============================================================================
# CONFIGURATION
# ==============================================================================
RTSP_CHANNELS = {
    "channel0": "rtsp://admin:saksham929@10.174.197.94:5543/live/channel0",
    "channel1": "rtsp://admin:saksham929@10.174.197.94:5543/live/channel1"
}

DEFAULT_CHANNEL = "channel0"
DEFAULT_JPEG_QUALITY = 72

# Buzzer / Siren Relay GPIO Pins (BCM 10, 14, 15, 18, 22)
# Pin 19 (BCM 10), Pin 8 (BCM 14), Pin 10 (BCM 15), Pin 12 (BCM 18), Pin 15 (BCM 22)
SIREN_PINS = [10, 14, 15, 18, 22]

# Ultrasonic Default Pins (BCM)
DEFAULT_TRIG_PIN = 23
DEFAULT_ECHO_PIN = 24

# ==============================================================================
# ZERO-LAG CAMERA MANAGER (Decoupled Capture & Fast-Encode Threads)
# ==============================================================================
class CameraManager:
    def __init__(self, channel: str = DEFAULT_CHANNEL, quality: int = DEFAULT_JPEG_QUALITY):
        self.channel = channel
        self.stream_url = RTSP_CHANNELS.get(channel, RTSP_CHANNELS["channel0"])
        self.quality = quality
        
        self.latest_jpeg: Optional[bytes] = None
        self.latest_timestamp: float = 0.0
        self.frame_width: int = 0
        self.frame_height: int = 0
        self.fps: float = 0.0
        self.connected: bool = False
        self.error_message: str = "Connecting..."
        
        # Zero-lag decoupled raw frame buffer (Strictly 1 instantaneous slot)
        self._raw_frame = None
        self._raw_frame_time: float = 0.0
        self._frame_event = threading.Event()
        self._frame_lock = threading.Lock()
        
        self._lock = threading.Lock()
        self._running = True
        
        # Decoupled Capture Worker (Drains RTSP stream with zero buffer)
        self._capture_thread = threading.Thread(target=self._capture_worker, daemon=True)
        # Decoupled Encode Worker (Pre-compresses freshest instantaneous frame)
        self._encode_thread = threading.Thread(target=self._encode_worker, daemon=True)
        
        self._capture_thread.start()
        self._encode_thread.start()

    def set_channel(self, channel: str):
        if channel in RTSP_CHANNELS and channel != self.channel:
            logger.info(f"Switching camera channel to {channel}")
            with self._lock:
                self.channel = channel
                self.stream_url = RTSP_CHANNELS[channel]
                self.connected = False
                self.error_message = f"Switching to {channel}..."
            with self._frame_lock:
                self._raw_frame = None
                self._raw_frame_time = 0.0
            self._frame_event.set()

    def set_custom_url(self, url: str):
        logger.info(f"Setting custom RTSP stream: {url}")
        with self._lock:
            self.channel = "custom"
            self.stream_url = url
            self.connected = False
            self.error_message = "Connecting to custom RTSP..."
        with self._frame_lock:
            self._raw_frame = None
            self._raw_frame_time = 0.0
        self._frame_event.set()

    def set_quality(self, quality: int):
        self.quality = max(30, min(95, quality))

    def get_latest_jpeg(self) -> Optional[bytes]:
        with self._lock:
            return self.latest_jpeg

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            latency_ms = round((time.time() - self.latest_timestamp) * 1000, 1) if self.latest_timestamp > 0 else 0
            return {
                "connected": self.connected,
                "channel": self.channel,
                "fps": round(self.fps, 1),
                "latency_ms": latency_ms,
                "width": self.frame_width,
                "height": self.frame_height,
                "quality": self.quality,
                "error": self.error_message if not self.connected else None
            }

    def _capture_worker(self):
        """Continuously decodes RTSP stream with low-delay zero-buffer flags."""
        while self._running:
            active_url = self.stream_url
            logger.info(f"Connecting to RTSP stream: {active_url}")
            container = None
            try:
                options = {
                    "rtsp_transport": "tcp",
                    "fflags": "nobuffer",
                    "flags": "low_delay",
                    "max_delay": "0",
                    "stimeout": "3000000"
                }
                container = av.open(active_url, options=options)
                stream = container.streams.video[0]
                
                with self._lock:
                    self.frame_width = stream.width
                    self.frame_height = stream.height
                    self.connected = True
                    self.error_message = ""
                logger.info(f"RTSP stream connected ({stream.width}x{stream.height})")

                for frame in container.decode(stream):
                    if not self._running or self.stream_url != active_url:
                        break

                    now = time.time()
                    # Keep ONLY the newest frame reference (drop older un-encoded frames)
                    with self._frame_lock:
                        self._raw_frame = frame
                        self._raw_frame_time = now
                    self._frame_event.set()

            except Exception as e:
                with self._lock:
                    self.connected = False
                    self.error_message = str(e)
                logger.warning(f"RTSP stream disconnected: {e}. Reconnecting in 1s...")
            finally:
                if container is not None:
                    try:
                        container.close()
                    except Exception:
                        pass
            time.sleep(1.0)

    def _encode_worker(self):
        """Pre-encodes freshest frame to JPEG at max speed with fast DCT."""
        last_processed_time = 0.0
        frame_times = []
        
        while self._running:
            if not self._frame_event.wait(timeout=0.1):
                continue
            self._frame_event.clear()

            with self._frame_lock:
                frame = self._raw_frame
                f_time = self._raw_frame_time

            if frame is None or f_time == last_processed_time:
                continue
            last_processed_time = f_time

            try:
                # Fast direct BGR array extraction
                arr = frame.to_ndarray(format="bgr24")
                
                # Fast DCT JPEG compression with 420 chroma subsampling
                jpeg = simplejpeg.encode_jpeg(
                    arr,
                    quality=self.quality,
                    colorspace="BGR",
                    colorsubsampling="420",
                    fastdct=True
                )

                now = time.time()
                frame_times.append(now)
                if len(frame_times) > 20:
                    frame_times.pop(0)
                if len(frame_times) > 1:
                    self.fps = (len(frame_times) - 1) / (frame_times[-1] - frame_times[0])

                with self._lock:
                    self.latest_jpeg = jpeg
                    self.latest_timestamp = f_time
                    self.frame_width = frame.width
                    self.frame_height = frame.height
            except Exception as e:
                logger.warning(f"Error encoding frame: {e}")

    def stop(self):
        self._running = False
        self._frame_event.set()


# ==============================================================================
# BUZZER / SIREN HARDWARE RELAY CONTROLLER (lgpio gpiochip0)
# ==============================================================================
class SirenController:
    def __init__(self, pins=SIREN_PINS):
        self.pins = pins
        self.active_high = True  # Default: Active-HIGH (0V=OFF, 3.3V=ON for standard buzzers and relays)
        self.is_on = False
        self.pulsing = False
        self.auto_proximity = True
        self.proximity_threshold = 30.0  # cm
        self.proximity_alert = False
        self.proximity_dist: Optional[float] = None
        self.proximity_mode = "pulse"  # "pulse" or "continuous"
        self.chip = None
        self._lock = threading.Lock()
        self._running = True
        self._init_gpio()

        self._proximity_thread = threading.Thread(target=self._proximity_beep_worker, daemon=True)
        self._proximity_thread.start()

    def _init_gpio(self):
        try:
            self.chip = lgpio.gpiochip_open(0)
            initial_val = 0 if self.active_high else 1  # 0 (LOW, 0V) for Active-HIGH
            for p in self.pins:
                try:
                    lgpio.gpio_claim_output(self.chip, p, initial_val)
                except Exception as e:
                    logger.warning(f"Could not claim BCM {p}: {e}")
            logger.info(f"Buzzer/Siren claimed on pins {self.pins} (Active-HIGH={self.active_high}, Initial Level={initial_val})")
        except Exception as e:
            logger.error(f"Failed to open gpiochip0 for siren: {e}")
            self.chip = None

    def _write_pins(self, high: bool):
        if self.chip is not None:
            # Active-HIGH: high -> 1 (3.3V), low -> 0 (0V)
            # Active-LOW : high -> 0 (0V),   low -> 1 (3.3V)
            val = 1 if (high if self.active_high else not high) else 0
            for p in self.pins:
                try:
                    lgpio.gpio_write(self.chip, p, val)
                except Exception:
                    pass

    def set_state(self, on: bool):
        with self._lock:
            self.is_on = on
            if on:
                self._write_pins(True)
            else:
                if not self.proximity_alert:
                    self._write_pins(False)
            logger.info(f"Buzzer manual state set to {'ON' if on else 'OFF'}")

    def set_polarity(self, active_high: bool):
        with self._lock:
            self.active_high = active_high
            high = self.is_on or self.pulsing or self.proximity_alert
            self._write_pins(high)
            logger.info(f"Buzzer polarity updated: Active-HIGH={self.active_high}")

    def pulse(self, duration: float = 2.5):
        def _pulse_worker():
            self.pulsing = True
            logger.info(f"Starting Buzzer Pulse for {duration} seconds...")
            self._write_pins(True)
            time.sleep(duration)
            with self._lock:
                self.pulsing = False
                if not self.is_on and not self.proximity_alert:
                    self._write_pins(False)
            logger.info("Buzzer Pulse completed.")

        t = threading.Thread(target=_pulse_worker, daemon=True)
        t.start()

    def update_proximity(self, dist_cm: Optional[float]):
        with self._lock:
            self.proximity_dist = dist_cm
            if (self.auto_proximity and 
                dist_cm is not None and 
                2.0 <= dist_cm <= self.proximity_threshold):
                self.proximity_alert = True
            else:
                self.proximity_alert = False

    def _proximity_beep_worker(self):
        while self._running:
            with self._lock:
                manual_active = self.is_on or self.pulsing
                alert = self.proximity_alert
                dist = self.proximity_dist
                mode = self.proximity_mode

            if manual_active:
                time.sleep(0.05)
                continue

            if alert:
                if mode == "continuous":
                    self._write_pins(True)
                    time.sleep(0.05)
                else:
                    # Dynamic beep rate:
                    # < 15cm: rapid warning beeps (0.07s on, 0.07s off)
                    # 15cm - 30cm: clear cadence beeps (0.12s on, 0.12s off)
                    if dist is not None and dist < 15.0:
                        on_time = 0.07
                        off_time = 0.07
                    else:
                        on_time = 0.12
                        off_time = 0.12

                    self._write_pins(True)
                    time.sleep(on_time)

                    with self._lock:
                        manual = self.is_on or self.pulsing

                    if not manual:
                        self._write_pins(False)
                    time.sleep(off_time)
            else:
                self._write_pins(False)
                time.sleep(0.05)

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "is_on": self.is_on,
                "active_high": self.active_high,
                "pulsing": self.pulsing,
                "proximity_alert": self.proximity_alert,
                "auto_proximity": self.auto_proximity,
                "proximity_threshold": self.proximity_threshold,
                "proximity_mode": self.proximity_mode,
                "proximity_dist": self.proximity_dist,
                "pins": self.pins,
                "available": self.chip is not None
            }

    def close(self):
        self._running = False
        with self._lock:
            self.is_on = False
            self.proximity_alert = False
            if self.chip is not None:
                try:
                    # Force LOW (0V) before release
                    for p in self.pins:
                        try:
                            lgpio.gpio_write(self.chip, p, 0 if self.active_high else 1)
                        except Exception:
                            pass
                    for p in self.pins:
                        try:
                            lgpio.gpio_free(self.chip, p)
                        except Exception:
                            pass
                    lgpio.gpiochip_close(self.chip)
                except Exception:
                    pass
                self.chip = None


# ==============================================================================
# ULTRASONIC SENSOR CONTROLLER (HC-SR04)
# ==============================================================================
class UltrasonicController:
    def __init__(self, trig_pin: int = DEFAULT_TRIG_PIN, echo_pin: int = DEFAULT_ECHO_PIN, siren_ctrl: Optional[SirenController] = None):
        self.trig_pin = trig_pin
        self.echo_pin = echo_pin
        self.siren_ctrl = siren_ctrl
        self.distance_cm: Optional[float] = None
        self.distance_in: Optional[float] = None
        self.alert_level: str = "CLEAR"  # "CLEAR", "WARNING", "CRITICAL", "DISCONNECTED"
        self.detected: bool = False
        self.sensor_obj = None
        
        self._lock = threading.Lock()
        self._running = True
        self._init_sensor()
        self._thread = threading.Thread(target=self._poll_worker, daemon=True)
        self._thread.start()

    def _init_sensor(self):
        try:
            from gpiozero import DistanceSensor
            if self.sensor_obj:
                try:
                    self.sensor_obj.close()
                except Exception:
                    pass
            self.sensor_obj = DistanceSensor(echo=self.echo_pin, trigger=self.trig_pin, max_distance=3.0)
            logger.info(f"Ultrasonic DistanceSensor initialized (TRIG={self.trig_pin}, ECHO={self.echo_pin})")
        except Exception as e:
            logger.warning(f"Could not initialize gpiozero DistanceSensor: {e}")
            self.sensor_obj = None

    def configure_pins(self, trig_pin: int, echo_pin: int):
        with self._lock:
            self.trig_pin = trig_pin
            self.echo_pin = echo_pin
            self._init_sensor()

    def _poll_worker(self):
        recent_readings = []
        while self._running:
            dist = None
            if self.sensor_obj is not None:
                try:
                    raw_m = self.sensor_obj.distance
                    val_cm = raw_m * 100.0
                    if val_cm >= 295.0:
                        dist = 300.0
                    elif val_cm > 2.0:
                        dist = round(val_cm, 1)
                except Exception:
                    dist = None

            with self._lock:
                if dist is not None:
                    recent_readings.append(dist)
                    if len(recent_readings) > 5:
                        recent_readings.pop(0)
                    sorted_readings = sorted(recent_readings)
                    median_dist = sorted_readings[len(sorted_readings) // 2]
                    
                    self.distance_cm = median_dist
                    self.distance_in = round(median_dist / 2.54, 1)
                    self.detected = True

                    if median_dist <= 30.0:
                        self.alert_level = "CRITICAL"
                    elif median_dist <= 60.0:
                        self.alert_level = "WARNING"
                    else:
                        self.alert_level = "CLEAR"
                else:
                    self.distance_cm = None
                    self.distance_in = None
                    self.detected = False
                    self.alert_level = "DISCONNECTED"

                current_dist = self.distance_cm if self.detected else None

            # Notify SirenController immediately of proximity status
            if self.siren_ctrl is not None:
                self.siren_ctrl.update_proximity(current_dist)

            time.sleep(0.08)  # ~12 Hz measurement rate

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "distance_cm": self.distance_cm,
                "distance_in": self.distance_in,
                "alert": self.alert_level,
                "detected": self.detected,
                "trigger_pin": self.trig_pin,
                "echo_pin": self.echo_pin
            }

    def close(self):
        self._running = False
        if self.sensor_obj:
            try:
                self.sensor_obj.close()
            except Exception:
                pass


# ==============================================================================
# FLASK WEB SERVER & API
# ==============================================================================
app = Flask(__name__)

camera_mgr = CameraManager()
siren_ctrl = SirenController()
ultrasonic_ctrl = UltrasonicController(siren_ctrl=siren_ctrl)

@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    return response

@app.route("/", methods=["GET"])
def index():
    host_ip = request.host.split(":")[0]
    return f"""<!DOCTYPE html>
<html>
<head>
    <meta http-equiv="refresh" content="0; url=http://{host_ip}:8080/">
    <title>Redirecting to Rover Dashboard...</title>
</head>
<body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; text-align: center; padding: 50px; background: #0f172a; color: #f8fafc;">
    <h2>Rover Web Dashboard is running on Port 8080</h2>
    <p style="font-size: 1.1rem; margin-top: 15px;">Redirecting you automatically to <a style="color: #38bdf8;" href="http://{host_ip}:8080/">http://{host_ip}:8080/</a>...</p>
</body>
</html>""", 200, {"Content-Type": "text/html"}

@app.route("/favicon.ico", methods=["GET"])
def favicon():
    return Response(status=204)

# Camera Endpoints
@app.route("/api/camera/snapshot", methods=["GET"])
def camera_snapshot():
    jpeg = camera_mgr.get_latest_jpeg()
    if jpeg is not None:
        res = Response(jpeg, mimetype="image/jpeg")
        res.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        res.headers["Pragma"] = "no-cache"
        res.headers["Expires"] = "0"
        res.headers["X-FPS"] = str(round(camera_mgr.fps, 1))
        return res
    else:
        return Response(b"Camera connecting...", status=503, mimetype="text/plain")

@app.route("/api/camera/stream", methods=["GET"])
def camera_stream():
    def generate_frames():
        last_sent_time = 0.0
        while True:
            jpeg = camera_mgr.get_latest_jpeg()
            curr_time = camera_mgr.latest_timestamp
            if jpeg is not None and curr_time > last_sent_time:
                last_sent_time = curr_time
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"
                )
            time.sleep(0.02)  # Up to 50 FPS push rate

    return Response(generate_frames(), mimetype="multipart/x-mixed-replace; boundary=frame")

@app.route("/api/camera/status", methods=["GET"])
def camera_status():
    return jsonify(camera_mgr.get_status())

@app.route("/api/camera/config", methods=["POST"])
def camera_config():
    data = request.get_json(silent=True) or {}
    if "custom_url" in data and data["custom_url"]:
        camera_mgr.set_custom_url(data["custom_url"])
    elif "channel" in data:
        camera_mgr.set_channel(data["channel"])
    if "quality" in data:
        camera_mgr.set_quality(int(data["quality"]))
    return jsonify({"success": True, "status": camera_mgr.get_status()})

# Siren Endpoints
@app.route("/api/siren/status", methods=["GET"])
def siren_status():
    return jsonify(siren_ctrl.get_status())

@app.route("/api/siren/set", methods=["POST"])
def siren_set():
    data = request.get_json(silent=True) or {}
    state = bool(data.get("state", False))
    siren_ctrl.set_state(state)
    return jsonify({"success": True, "status": siren_ctrl.get_status()})

@app.route("/api/siren/polarity", methods=["POST"])
def siren_polarity():
    data = request.get_json(silent=True) or {}
    active_high = bool(data.get("active_high", False))
    siren_ctrl.set_polarity(active_high)
    return jsonify({"success": True, "status": siren_ctrl.get_status()})

@app.route("/api/siren/pulse", methods=["POST"])
def siren_pulse():
    data = request.get_json(silent=True) or {}
    duration = float(data.get("duration", 2.5))
    siren_ctrl.pulse(duration)
    return jsonify({"success": True, "pulsing": True, "duration": duration})

@app.route("/api/siren/proximity", methods=["POST"])
def siren_proximity():
    data = request.get_json(silent=True) or {}
    if "enabled" in data:
        siren_ctrl.auto_proximity = bool(data["enabled"])
    if "threshold" in data:
        siren_ctrl.proximity_threshold = float(data["threshold"])
    if "mode" in data and data["mode"] in ["pulse", "continuous"]:
        siren_ctrl.proximity_mode = data["mode"]
    return jsonify({"success": True, "status": siren_ctrl.get_status()})

# Ultrasonic Endpoints
@app.route("/api/ultrasonic/status", methods=["GET"])
def ultrasonic_status():
    return jsonify(ultrasonic_ctrl.get_status())

@app.route("/api/ultrasonic/config", methods=["POST"])
def ultrasonic_config():
    data = request.get_json(silent=True) or {}
    trig = int(data.get("trigger_pin", DEFAULT_TRIG_PIN))
    echo = int(data.get("echo_pin", DEFAULT_ECHO_PIN))
    ultrasonic_ctrl.configure_pins(trig, echo)
    return jsonify({"success": True, "status": ultrasonic_ctrl.get_status()})

# Combined Telemetry
@app.route("/api/hardware/status", methods=["GET"])
def hardware_status():
    return jsonify({
        "camera": camera_mgr.get_status(),
        "siren": siren_ctrl.get_status(),
        "ultrasonic": ultrasonic_ctrl.get_status()
    })

if __name__ == "__main__":
    def handle_exit(signum, frame):
        logger.info(f"Signal {signum} received. Cleaning up hardware and shutting down...")
        camera_mgr.stop()
        siren_ctrl.close()
        ultrasonic_ctrl.close()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_exit)
    signal.signal(signal.SIGTERM, handle_exit)

    port = int(os.environ.get("HARDWARE_PORT", 8088))
    logger.info(f"Starting Hardware API server on port {port}...")
    try:
        app.run(host="0.0.0.0", port=port, threaded=True, debug=False)
    finally:
        camera_mgr.stop()
        siren_ctrl.close()
        ultrasonic_ctrl.close()
