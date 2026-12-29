import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ==========================================
# Camera & RTSP Stream Settings (Zero-Lag Tuning)
# ==========================================
CAMERA_HOST = os.environ.get("CAMERA_HOST", "10.174.197.94")
CAMERA_PORT = int(os.environ.get("CAMERA_PORT", 5543))
# Low-latency camera stream selection:
# /live/channel1 = Sub-stream (640x360 @ 20fps, ~4ms decode, ZERO lag, ideal for Pi AI)
# /live/channel0 = Main-stream (2304x1296 @ 20fps, 3MP Full HD)
CAMERA_PATH = os.environ.get("CAMERA_PATH", "/live/channel1")
CAMERA_USER = os.environ.get("CAMERA_USER", "admin")
CAMERA_PASS = os.environ.get("CAMERA_PASS", "saksham929")

# Raw URL without credentials
RTSP_BASE_URL = f"rtsp://{CAMERA_HOST}:{CAMERA_PORT}{CAMERA_PATH}"

# Authenticated RTSP URL
RTSP_AUTH_URL = f"rtsp://{CAMERA_USER}:{CAMERA_PASS}@{CAMERA_HOST}:{CAMERA_PORT}{CAMERA_PATH}"

# Low-latency video stream preferences
TARGET_FPS = 12  # Smooth 10-15 FPS delivery
STREAM_WIDTH = 640
STREAM_HEIGHT = 480
JPEG_QUALITY = 72  # Fast encoding, compact frames, zero buffer bloat
RTSP_TIMEOUT_SEC = 2.0

# ==========================================
# Bluetooth Speaker & Voice Alert Settings
# ==========================================
BLUETOOTH_SPEAKER_NAME = os.environ.get("BLUETOOTH_SPEAKER_NAME", "Mini boost 4")
BLUETOOTH_SPEAKER_MAC = os.environ.get("BLUETOOTH_SPEAKER_MAC", "41:42:69:E0:C0:60")
BLUETOOTH_SPEAKER_ENABLED = os.environ.get("BLUETOOTH_SPEAKER_ENABLED", "true").lower() in ("true", "1", "yes")

# Audio alert voice clips (The user's voice alert is played via Bluetooth speaker)
FIRE_ALERT_AUDIO_STANDARD = os.path.join(BASE_DIR, "static", "sounds", "fire_alert_standard.wav")
FIRE_ALERT_AUDIO_RAW = os.path.join(BASE_DIR, "static", "sounds", "fire_alert.mp3")
FIRE_ALERT_AUDIO_WEB = "/static/sounds/fire_alert_padded.mp3"
FIRE_ALERT_AUDIO_RTSP = os.path.join(BASE_DIR, "static", "sounds", "fire_alert_padded_8k.wav")
FIRE_ALERT_VOLUME = float(os.environ.get("FIRE_ALERT_VOLUME", "1.0"))  # 1.0 = 100% volume for alert

# ==========================================
# Camera Integrated Speaker & RTSP Settings (Legacy Fallback)
# ==========================================
# Backchannel stream to integrated speaker in CP PLUS camera
CAMERA_SPEAKER_PATH = os.environ.get("CAMERA_SPEAKER_PATH", "/live/channel0")
CAMERA_SPEAKER_RTSP_URL = f"rtsp://{CAMERA_USER}:{CAMERA_PASS}@{CAMERA_HOST}:{CAMERA_PORT}{CAMERA_SPEAKER_PATH}"
CAMERA_SPEAKER_RAW_URL = f"rtsp://{CAMERA_HOST}:{CAMERA_PORT}{CAMERA_SPEAKER_PATH}"
CAMERA_SPEAKER_SAMPLE_RATE = 8000
CAMERA_SPEAKER_CODEC = "pcm_mulaw"

# ==========================================
# Raspberry Pi Hardware & Siren Settings
# ==========================================
# User specified pins 10, 14.
# We also include BCM 15 (Physical Pin 10) to support both physical header and BCM wiring!
SIREN_PIN_1 = int(os.environ.get("SIREN_PIN_1", 10))  # BCM 10 (Physical Pin 19)
SIREN_PIN_2 = int(os.environ.get("SIREN_PIN_2", 14))  # BCM 14 (Physical Pin 8)
SIREN_PIN_3 = int(os.environ.get("SIREN_PIN_3", 15))  # BCM 15 (Physical Pin 10)
SIREN_ACTIVE_HIGH = True  # Can be toggled to False for Active-Low relays
SIREN_TEST_DURATION = 2.5  # Seconds for buzzer test pulse

# ==========================================
# Detection & Capture Decision Rules (Roadmap Sec 4)
# ==========================================
# Rule 1: Confidence threshold above about 0.60 to 0.70
CONFIDENCE_THRESHOLD = 0.65

# Rule 2: Temporal consistency: Seen in 3 consecutive frames
CONSECUTIVE_FRAMES_REQUIRED = 3

# Rule 3: Sharpness score minimum (Laplacian variance)
MIN_SHARPNESS_SCORE = 30.0

# Rule 4: Minimum bounding box area (% of total frame area)
MIN_BBOX_AREA_RATIO = 0.025  # At least 2.5% of screen
MAX_BBOX_EDGE_MARGIN = 0.02  # Reject if clipped < 2% from frame edges

# Rule 5: Spatial-temporal deduplication (avoids saving same object 50 times)
DEDUP_DISTANCE_METERS = 5.0
DEDUP_TIME_SECONDS = 35.0

# ==========================================
# Storage & Directories
# ==========================================
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "rover_detections.db")

CAPTURES_RAW_DIR = os.path.join(BASE_DIR, "captures", "raw")
CAPTURES_ANNOTATED_DIR = os.path.join(BASE_DIR, "captures", "annotated")
MODELS_DIR = os.path.join(BASE_DIR, "models")

for d in [DATA_DIR, CAPTURES_RAW_DIR, CAPTURES_ANNOTATED_DIR, MODELS_DIR]:
    os.makedirs(d, exist_ok=True)

# ==========================================
# Web Server Settings
# ==========================================
SERVER_HOST = "0.0.0.0"
SERVER_PORT = int(os.environ.get("PORT", 5000))
SECRET_KEY = os.environ.get("SECRET_KEY", "rover-detection-secret-2026")
