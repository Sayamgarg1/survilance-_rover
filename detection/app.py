import os
import io
import time
import json
import queue
import logging
from flask import (
    Flask, render_template, Response, request,
    jsonify, send_file, send_from_directory
)

from config import (
    SERVER_HOST, SERVER_PORT, SECRET_KEY,
    CAPTURES_RAW_DIR, CAPTURES_ANNOTATED_DIR,
    RTSP_BASE_URL, CAMERA_USER, CAMERA_PASS,
    SIREN_PIN_1, SIREN_PIN_2, SIREN_PIN_3, TARGET_FPS
)
import database
from gpio_controller import siren_controller
from camera_speaker import camera_speaker
from gps_tracker import gps_tracker
from video_streamer import video_streamer
from capture_decision import capture_decision_engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("RoverServer")

app = Flask(__name__)
app.secret_key = SECRET_KEY

# Event queue subscribers for Server-Sent Events (SSE)
sse_subscribers = []

def broadcast_event(event_data: dict):
    """Deliver real-time event to all connected SSE browser clients."""
    payload = f"data: {json.dumps(event_data)}\n\n"
    dead_subscribers = []
    for q in sse_subscribers:
        try:
            q.put_nowait(payload)
        except Exception:
            dead_subscribers.append(q)
    for q in dead_subscribers:
        if q in sse_subscribers:
            sse_subscribers.remove(q)

# Connect capture engine callback to SSE broadcast
capture_decision_engine.register_callback(broadcast_event)

# ==============================================================================
# HTML Page Routes
# ==============================================================================

@app.route("/")
def index():
    """Live Detection & Rover Control Center Dashboard."""
    stats = database.get_stats_summary()
    siren_stat = siren_controller.get_status()
    speaker_stat = camera_speaker.get_status()
    stream_stat = video_streamer.get_stream_status()
    telemetry = gps_tracker.get_position()
    return render_template(
        "index.html",
        active_tab="live",
        stats=stats,
        siren=siren_stat,
        speaker=speaker_stat,
        stream=stream_stat,
        telemetry=telemetry,
        rtsp_url=RTSP_BASE_URL,
        siren_pins=(SIREN_PIN_1, SIREN_PIN_2, SIREN_PIN_3)
    )

@app.route("/gallery")
def gallery():
    """Captured Photos Gallery with interactive filter & modal."""
    return render_template("gallery.html", active_tab="gallery")

@app.route("/map")
def map_view():
    """Fullscreen interactive Leaflet Map with Rover GPS & detection pins."""
    return render_template("map.html", active_tab="map")

@app.route("/reports")
def reports():
    """Detections Analytics, Class Breakdown & CSV Export."""
    stats = database.get_stats_summary()
    alerts = database.get_recent_alerts(limit=10)
    return render_template("reports.html", active_tab="reports", stats=stats, alerts=alerts)

@app.route("/settings")
def settings():
    """Camera, GPIO Pins 10/14/15, and Detection Thresholds Settings."""
    siren_stat = siren_controller.get_status()
    speaker_stat = camera_speaker.get_status()
    stream_stat = video_streamer.get_stream_status()
    return render_template(
        "settings.html",
        active_tab="settings",
        siren=siren_stat,
        speaker=speaker_stat,
        stream=stream_stat,
        camera_user=CAMERA_USER,
        siren_pin_1=SIREN_PIN_1,
        siren_pin_2=SIREN_PIN_2,
        siren_pin_3=SIREN_PIN_3
    )

# ==============================================================================
# Ultra-Low Latency Zero-Lag Video Stream (MJPEG)
# ==============================================================================

def generate_video_stream():
    """
    Generator yielding multipart MJPEG stream.
    Zero-Lag: Grabs pre-encoded annotated JPEG frames directly from the
    asynchronous vision pipeline with zero duplicate CPU decoding.
    """
    frame_interval = 1.0 / TARGET_FPS
    while True:
        jpeg_bytes = video_streamer.get_annotated_jpeg()
        if jpeg_bytes is None:
            time.sleep(0.04)
            continue

        yield (b"--frame\r\n"
               b"Content-Type: image/jpeg\r\n\r\n" + jpeg_bytes + b"\r\n")
        time.sleep(frame_interval)

@app.route("/video_feed")
def video_feed():
    """Instant low-latency multipart MJPEG video stream."""
    return Response(
        generate_video_stream(),
        mimetype="multipart/x-mixed-replace; boundary=frame"
    )

# ==============================================================================
# Real-Time Server-Sent Events (SSE) Route
# ==============================================================================

@app.route("/api/stream/events")
def stream_events():
    """Real-time SSE event stream for live updates (no page refresh)."""
    def event_stream():
        q = queue.Queue(maxsize=30)
        sse_subscribers.append(q)
        try:
            init_event = {
                "type": "init",
                "siren": siren_controller.get_status(),
                "speaker": camera_speaker.get_status(),
                "telemetry": gps_tracker.get_position(),
                "stream": video_streamer.get_stream_status()
            }
            yield f"data: {json.dumps(init_event)}\n\n"

            while True:
                try:
                    msg = q.get(timeout=4.0)
                    yield msg
                except queue.Empty:
                    hb = {
                        "type": "telemetry_tick",
                        "telemetry": gps_tracker.get_position(),
                        "siren": siren_controller.get_status(),
                        "speaker": camera_speaker.get_status()
                    }
                    yield f"data: {json.dumps(hb)}\n\n"
        finally:
            if q in sse_subscribers:
                sse_subscribers.remove(q)

    return Response(event_stream(), mimetype="text/event-stream")

# ==============================================================================
# Siren & GPIO Relay Control API (Pins 10, 14, 15)
# ==============================================================================

@app.route("/api/siren/status", methods=["GET"])
def get_siren_status():
    return jsonify(siren_controller.get_status())

@app.route("/api/siren/activate", methods=["POST"])
def activate_siren_api():
    req = request.get_json(silent=True) or {}
    reason = req.get("reason", "Manual activation from Web UI")
    status = siren_controller.activate_siren(reason)
    broadcast_event({"type": "siren_alert", "siren": status, "reason": reason})
    return jsonify({"success": True, "siren": status})

@app.route("/api/siren/mute", methods=["POST"])
def mute_siren_api():
    status = siren_controller.mute_siren()
    camera_speaker.stop_fire_alert_loop()
    broadcast_event({
        "type": "siren_update",
        "siren": status,
        "speaker": camera_speaker.get_status()
    })
    return jsonify({"success": True, "siren": status, "speaker": camera_speaker.get_status()})

@app.route("/api/siren/reset", methods=["POST"])
def reset_siren_api():
    status = siren_controller.reset_siren()
    camera_speaker.stop_fire_alert_loop()
    broadcast_event({
        "type": "siren_update",
        "siren": status,
        "speaker": camera_speaker.get_status()
    })
    return jsonify({"success": True, "siren": status, "speaker": camera_speaker.get_status()})

@app.route("/api/siren/test", methods=["POST"])
def test_siren_api():
    """Pulse siren for 2.5s using current polarity."""
    status = siren_controller.test_siren()
    broadcast_event({"type": "siren_test", "siren": status})
    return jsonify({"success": True, "siren": status, "message": "Triggered 2.5s siren test pulse on Pins 10, 14, 15"})

@app.route("/api/siren/polarity", methods=["POST"])
def set_siren_polarity_api():
    """Switch between Active-HIGH (3.3V on) and Active-LOW (0V on) relay logic."""
    data = request.get_json(silent=True) or {}
    active_high = bool(data.get("active_high", True))
    status = siren_controller.set_polarity(active_high)
    broadcast_event({"type": "siren_update", "siren": status})
    return jsonify({"success": True, "siren": status})

# ==============================================================================
# Camera Integrated Speaker & Audio Alert API
# ==============================================================================

@app.route("/api/audio/status", methods=["GET"])
def get_audio_status():
    """Return live status of camera integrated speaker."""
    return jsonify(camera_speaker.get_status())

@app.route("/api/audio/close", methods=["POST"])
@app.route("/api/audio/stop", methods=["POST"])
def close_audio_api():
    """
    Close / Stop button handler for the Camera Integrated Speaker Audio Alert.
    Immediately stops the looping voice announcement on the camera speaker and web client.
    """
    speaker_stat = camera_speaker.stop_fire_alert_loop()
    broadcast_event({
        "type": "fire_audio_loop_stop",
        "speaker": speaker_stat,
        "message": "Audio alert loop stopped via Close Audio Button"
    })
    return jsonify({"success": True, "speaker": speaker_stat, "message": "Camera speaker audio stopped successfully"})

@app.route("/api/audio/start", methods=["POST"])
def start_audio_api():
    """Manually start looping voice alert on camera speaker."""
    data = request.get_json(silent=True) or {}
    reason = data.get("reason", "Manual trigger from Web UI")
    speaker_stat = camera_speaker.start_fire_alert_loop(reason=reason)
    broadcast_event({
        "type": "fire_audio_loop_start",
        "speaker": speaker_stat,
        "reason": reason
    })
    return jsonify({"success": True, "speaker": speaker_stat})

@app.route("/api/audio/test", methods=["POST"])
def test_audio_api():
    """Play a test pulse on the Bluetooth speaker."""
    speaker_stat = camera_speaker.test_camera_speaker(duration_sec=3.5)
    broadcast_event({
        "type": "speaker_test",
        "speaker": speaker_stat,
        "message": "Bluetooth speaker test pulse initiated"
    })
    return jsonify({"success": True, "speaker": speaker_stat, "message": "Triggered 3.5s speaker test pulse on Bluetooth speaker"})

@app.route("/api/audio/reconnect", methods=["POST"])
def reconnect_audio_api():
    """Reconnect Bluetooth speaker and refresh PipeWire audio sink."""
    res = camera_speaker.reconnect_bluetooth()
    broadcast_event({
        "type": "speaker_update",
        "speaker": camera_speaker.get_status(),
        "message": f"Bluetooth speaker status: {res.get('speaker_name', 'Mini boost 4')}"
    })
    return jsonify(res)

@app.route("/api/audio/upload", methods=["POST"])
def upload_voice_audio():
    """Upload custom voice sound file given by user (e.g. .wav or .mp3)."""
    if "file" not in request.files:
        return jsonify({"success": False, "error": "No audio file provided"}), 400
    file = request.files["file"]
    if not file or file.filename == "":
        return jsonify({"success": False, "error": "Empty filename"}), 400

    filename = file.filename.lower()
    ext = os.path.splitext(filename)[1]
    if ext not in [".wav", ".mp3", ".ogg", ".m4a", ".aac"]:
        return jsonify({"success": False, "error": "Only .wav, .mp3, .ogg audio files are supported"}), 400

    from config import BASE_DIR
    target_raw = os.path.join(BASE_DIR, "static", "sounds", "fire_alert.mp3")
    standard_wav = os.path.join(BASE_DIR, "static", "sounds", "fire_alert_standard.wav")
    padded_mp3 = os.path.join(BASE_DIR, "static", "sounds", "fire_alert_padded.mp3")

    temp_save = os.path.join(BASE_DIR, "static", "sounds", "uploaded_voice" + ext)
    file.save(temp_save)

    # Convert to 44.1kHz stereo PCM WAV for ultra-fast, zero-lag PipeWire Bluetooth playback
    import subprocess
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-i", temp_save, "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", standard_wav],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10
        )
        subprocess.run(
            ["ffmpeg", "-y", "-i", temp_save, "-ar", "44100", "-ac", "2", "-b:a", "128k", target_raw],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10
        )
        subprocess.run(
            ["ffmpeg", "-y", "-i", standard_wav, "-af", "apad=pad_dur=0.3", "-ar", "44100", "-ac", "2", "-b:a", "128k", padded_mp3],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10
        )
        camera_speaker.audio_file_local = standard_wav
    except Exception as e:
        logger.error(f"Error converting uploaded voice file: {e}")

    speaker_stat = camera_speaker.get_status()
    broadcast_event({
        "type": "speaker_update",
        "speaker": speaker_stat,
        "message": f"Updated voice alert to: {file.filename}"
    })
    return jsonify({"success": True, "message": f"Voice alert updated to {file.filename}", "speaker": speaker_stat})

# ==============================================================================
# Rover Movement & Telemetry API
# ==============================================================================

@app.route("/api/telemetry", methods=["GET"])
def get_telemetry():
    return jsonify({
        "telemetry": gps_tracker.get_position(),
        "siren": siren_controller.get_status(),
        "stream": video_streamer.get_stream_status()
    })

@app.route("/api/rover/control", methods=["POST"])
def rover_control():
    data = request.get_json(silent=True) or {}
    direction = data.get("command", "stop").upper()
    speed = int(data.get("speed", 50))
    gps_tracker.set_movement(direction, speed)
    return jsonify({
        "success": True,
        "movement": direction,
        "speed": speed,
        "telemetry": gps_tracker.get_position()
    })

# ==============================================================================
# Detections & Photo Captures API
# ==============================================================================

@app.route("/api/detections", methods=["GET"])
def list_detections():
    limit = int(request.args.get("limit", 50))
    offset = int(request.args.get("offset", 0))
    category = request.args.get("category")
    class_name = request.args.get("class_name")
    date_from = request.args.get("date_from")
    date_to = request.args.get("date_to")
    search = request.args.get("search")

    items, total = database.get_detections(
        limit=limit,
        offset=offset,
        category=category,
        class_name=class_name,
        date_from=date_from,
        date_to=date_to,
        search=search
    )
    return jsonify({"detections": items, "total": total, "limit": limit, "offset": offset})

@app.route("/api/detections/<int:det_id>", methods=["GET"])
def get_single_detection(det_id):
    item = database.get_detection_by_id(det_id)
    if not item:
        return jsonify({"error": "Detection not found"}), 404
    return jsonify(item)

@app.route("/api/detections/<int:det_id>", methods=["DELETE"])
def delete_detection_api(det_id):
    success = database.delete_detection(det_id)
    return jsonify({"success": success})

# ==============================================================================
# Simulation & Test Injection API
# ==============================================================================

@app.route("/api/simulate/detect", methods=["POST"])
def simulate_detection():
    """Inject scenario (fire, bench, garbage) to test pipeline."""
    data = request.get_json(silent=True) or {}
    scenario = data.get("scenario", "fire")
    video_streamer.inject_scenario(scenario, duration_sec=8.0)
    if scenario == "fire":
        camera_speaker.start_fire_alert_loop(reason="Test Fire Simulation Injected")
        broadcast_event({
            "type": "fire_audio_loop_start",
            "speaker": camera_speaker.get_status(),
            "reason": "Test Fire Simulation"
        })
    return jsonify({"success": True, "injected_scenario": scenario, "duration": 8.0, "speaker": camera_speaker.get_status()})

@app.route("/api/camera/reconnect", methods=["POST"])
def camera_reconnect():
    """Trigger manual RTSP reconnect."""
    video_streamer.trigger_reconnect()
    return jsonify({"success": True, "message": "RTSP reconnection requested"})

# ==============================================================================
# Reports & CSV Export Route
# ==============================================================================

@app.route("/api/reports/summary", methods=["GET"])
def reports_summary():
    stats = database.get_stats_summary()
    return jsonify(stats)

@app.route("/api/reports/export.csv", methods=["GET"])
def export_csv_file():
    category = request.args.get("category")
    date_from = request.args.get("date_from")
    date_to = request.args.get("date_to")

    csv_data = database.export_csv(category=category, date_from=date_from, date_to=date_to)
    filename = f"rover_detections_{time.strftime('%Y%m%d_%H%M%S')}.csv"

    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

# ==============================================================================
# Static Media Image Delivery
# ==============================================================================

@app.route("/captures/raw/<filename>")
def serve_raw_capture(filename):
    return send_from_directory(CAPTURES_RAW_DIR, filename)

@app.route("/captures/annotated/<filename>")
def serve_annotated_capture(filename):
    return send_from_directory(CAPTURES_ANNOTATED_DIR, filename)

if __name__ == "__main__":
    logger.info(f"Starting Optimized Rover Detection Web Server on {SERVER_HOST}:{SERVER_PORT}")
    logger.info(f"Camera RTSP Target: {RTSP_BASE_URL} (User: {CAMERA_USER})")
    logger.info(f"Siren Pins: {SIREN_PIN_1}, {SIREN_PIN_2}, {SIREN_PIN_3}")
    app.run(host=SERVER_HOST, port=SERVER_PORT, debug=False, threaded=True)
