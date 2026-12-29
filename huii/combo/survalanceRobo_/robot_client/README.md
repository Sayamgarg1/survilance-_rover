# CampusCare Raspberry Pi Camera Client

Standalone client for a Raspberry Pi with a camera module (or USB camera).
It **never opens inbound network ports** on the Pi; instead, it polls the CampusCare server over HTTPS using a per-device secret token.

## Scope & Safety Rules
- Captures **1 to 3 still JPEG images** only (no video streaming, no facial recognition, no person identification).
- Supports **stationary or manually guided placement** (`--guided`): a campus staff member places the unit at the location and confirms capture.
- Checks `emergency_stop` on every heartbeat and before capture, halting immediately if an administrator triggers Emergency Stop.
- The server strips any EXIF metadata and requires a human administrator to review uploaded evidence and record an outcome.

## Setup on Raspberry Pi
```bash
cd robot_client
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# If using USB camera instead of Pi Camera (picamera2):
pip install opencv-python-headless
```

## Run
1. Sign in as a Superadmin on CampusCare (`/admin/manage`), register your Pi device (e.g., `RPI-PI-01`), and copy the generated device token.
2. Run the client (use `https://` in deployment):
```bash
export CAMPUSCARE_SERVER_URL="https://your-campuscare-server.example"
export CAMPUSCARE_DEVICE_TOKEN="your-secret-device-token"
python client.py --guided --frames 2
```

For testing without physical camera hardware attached, pass `--allow-synthetic-camera --once` (or use the web app's built-in **Simulator Mode**).

