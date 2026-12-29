"""CampusCare Raspberry Pi Camera Inspection Client (No inbound ports required).

Polls the CampusCare server over HTTPS/HTTP using a per-device Bearer token,
respects emergency stops immediately, and captures 1-3 still JPEG frames
using picamera2 or OpenCV in a stationary or manually guided workflow.
"""

import argparse
import io
import os
import shlex
import subprocess
import sys
import time
import requests

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None
    ImageDraw = None


def capture_still_frames(
    count: int,
    allow_synthetic: bool = False,
    exact_location: str = "",
) -> list[bytes]:
    """Capture 1-3 still JPEG frames using picamera2 or OpenCV (no video, no face detection)."""
    count = max(1, min(3, count))
    frames: list[bytes] = []

    # 1. Try picamera2 (Raspberry Pi OS native camera stack)
    try:
        from picamera2 import Picamera2  # type: ignore

        picam = Picamera2()
        config = picam.create_still_configuration(main={"size": (1280, 720)})
        picam.configure(config)
        picam.start()
        time.sleep(0.8)
        try:
            for _ in range(count):
                buf = io.BytesIO()
                picam.capture_file(buf, format="jpeg")
                frames.append(buf.getvalue())
                time.sleep(0.4)
        finally:
            picam.stop()
        return frames
    except ImportError:
        pass

    # 2. Try OpenCV VideoCapture (USB webcam or Pi V4L2 device)
    try:
        import cv2  # type: ignore

        cap = cv2.VideoCapture(0)
        if cap.isOpened():
            try:
                for _ in range(count):
                    ok, frame = cap.read()
                    if ok and frame is not None:
                        ok_enc, encoded = cv2.imencode(".jpg", frame)
                        if ok_enc:
                            frames.append(encoded.tobytes())
                    time.sleep(0.3)
            finally:
                cap.release()
            if frames:
                return frames
    except ImportError:
        pass

    # 3. Optional dry-run / synthetic camera fallback when testing client without physical camera
    if allow_synthetic and Image is not None and ImageDraw is not None:
        for idx in range(1, count + 1):
            img = Image.new("RGB", (800, 480), color=(14, 18, 36))
            draw = ImageDraw.Draw(img)
            draw.text((32, 32), f"PI CLIENT CAMERA FRAME #{idx} (--allow-synthetic-camera)", fill=(240, 248, 255))
            if exact_location:
                draw.text((32, 72), f"Target Location: {exact_location[:62]}", fill=(103, 232, 249))
            draw.text((32, 112), f"Captured UTC: {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())}", fill=(125, 211, 252))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=85)
            frames.append(buf.getvalue())
        return frames

    raise RuntimeError("No camera available (neither picamera2 nor OpenCV VideoCapture succeeded).")


def post_status(session: requests.Session, base_url: str, job_id: int, status_val: str, notes: str = "", err: str = "") -> None:
    resp = session.post(
        f"{base_url}/api/robot/jobs/{job_id}/status",
        json={"status": status_val, "device_notes": notes or None, "error_message": err or None},
        timeout=15,
    )
    resp.raise_for_status()


def _check_emergency_stop(session: requests.Session, base_url: str, status_val: str = "busy") -> bool:
    hb = session.post(f"{base_url}/api/robot/heartbeat", json={"status": status_val}, timeout=10)
    return hb.ok and bool(hb.json().get("emergency_stop"))


def run_client(
    base_url: str,
    token: str,
    poll_seconds: int,
    frames_count: int,
    guided: bool,
    allow_synthetic: bool,
    navigate_cmd: str,
    travel_seconds: float,
    once: bool,
) -> int:
    session = requests.Session()
    session.headers.update({"Authorization": f"Bearer {token}"})

    print(f"[CampusCare Pi Client] Polling {base_url} every {poll_seconds}s (no open inbound ports).")

    while True:
        try:
            hb = session.post(f"{base_url}/api/robot/heartbeat", json={"status": "online"}, timeout=10)
            hb.raise_for_status()
            hb_data = hb.json()
            if hb_data.get("emergency_stop"):
                print("[EMERGENCY STOP] Server reports Emergency Stop active. Halting polling/movement.")
                time.sleep(poll_seconds)
                if once:
                    return 0
                continue

            poll_resp = session.get(f"{base_url}/api/robot/jobs/poll", timeout=15)
            poll_resp.raise_for_status()
            poll_data = poll_resp.json()
            if poll_data.get("emergency_stop"):
                print("[EMERGENCY STOP] Halting immediately.")
                if once:
                    return 0
                time.sleep(poll_seconds)
                continue

            job = poll_data.get("job")
            if job is None:
                if once:
                    print("[CampusCare Pi Client] No queued jobs.")
                    return 0
                time.sleep(poll_seconds)
                continue

            job_id = job["id"]
            exact_location = job.get("exact_location") or f"{job['building']} -> {job['floor']} -> {job['location_text']}"
            print(f"[JOB RECEIVED] {job['job_code']} -> {exact_location}")
            print(f"  Instructions: {job.get('instructions') or 'Capture still frames'}")

            post_status(
                session,
                base_url,
                job_id,
                "accepted",
                notes=f"Robot accepted request for {exact_location}.",
            )

            if _check_emergency_stop(session, base_url, "busy"):
                post_status(session, base_url, job_id, "cancelled", err="Aborted due to Emergency Stop.")
                continue

            post_status(
                session,
                base_url,
                job_id,
                "travelling",
                notes=f"Navigating to exact location: {exact_location}.",
            )
            print(f"[TRAVELLING] Moving to exact location: {exact_location}")

            try:
                if navigate_cmd:
                    nav_env = os.environ.copy()
                    nav_env.update(
                        {
                            "CAMPUSCARE_TARGET_BUILDING": str(job.get("building", "")),
                            "CAMPUSCARE_TARGET_FLOOR": str(job.get("floor", "")),
                            "CAMPUSCARE_TARGET_LOCATION": str(job.get("location_text", "")),
                            "CAMPUSCARE_EXACT_LOCATION": exact_location,
                        }
                    )
                    subprocess.run(shlex.split(navigate_cmd), env=nav_env, check=True)
                elif guided:
                    input(f"Place the Raspberry Pi camera at {exact_location}, then press [Enter] to capture...")
                elif travel_seconds > 0:
                    time.sleep(travel_seconds)

                # Re-check emergency stop once at exact location
                if _check_emergency_stop(session, base_url, "busy"):
                    post_status(session, base_url, job_id, "cancelled", err="Aborted due to Emergency Stop.")
                    continue

                post_status(
                    session,
                    base_url,
                    job_id,
                    "in_progress",
                    notes=f"Arrived at {exact_location}; capturing still verification photo(s).",
                )
                print(f"[AT LOCATION] Capturing {frames_count} still frame(s) at {exact_location}...")

                raw_frames = capture_still_frames(
                    frames_count,
                    allow_synthetic=allow_synthetic,
                    exact_location=exact_location,
                )
                files = [
                    ("images", (f"capture_{idx}.jpg", data, "image/jpeg"))
                    for idx, data in enumerate(raw_frames, start=1)
                ]
                up_resp = session.post(
                    f"{base_url}/api/robot/jobs/{job_id}/evidence",
                    files=files,
                    data={"device_notes": f"Verified at {exact_location}; sent {len(raw_frames)} photo(s) to Admin."},
                    timeout=30,
                )
                up_resp.raise_for_status()
                print(f"[JOB COMPLETE] Sent {len(raw_frames)} photo(s) to Admin for {job['job_code']}.")
            except Exception as cap_exc:
                err_msg = f"Navigation/capture failed: {cap_exc}"
                print(f"[JOB FAILED] {err_msg}", file=sys.stderr)
                try:
                    post_status(session, base_url, job_id, "failed", err=err_msg)
                except Exception:
                    pass

            if once:
                return 0

        except requests.RequestException as net_exc:
            print(f"[NETWORK ERROR] {net_exc}", file=sys.stderr)
            if once:
                return 1

        time.sleep(poll_seconds)


def main() -> int:
    parser = argparse.ArgumentParser(description="CampusCare Raspberry Pi Camera Client")
    parser.add_argument(
        "--server",
        default=os.getenv("CAMPUSCARE_SERVER_URL", "http://127.0.0.1:8000"),
        help="CampusCare backend base URL (use https:// in production)",
    )
    parser.add_argument(
        "--token",
        default=os.getenv("CAMPUSCARE_DEVICE_TOKEN", ""),
        help="Per-device secret token issued by Superadmin",
    )
    parser.add_argument("--poll-seconds", type=int, default=5)
    parser.add_argument("--frames", type=int, default=2, help="Number of still frames (1 to 3)")
    parser.add_argument(
        "--guided",
        action="store_true",
        help="Wait for operator [Enter] confirmation once placed at the location",
    )
    parser.add_argument(
        "--navigate-cmd",
        default="",
        help="Optional local rover navigation command run during travelling stage (receives CAMPUSCARE_TARGET_* env vars)",
    )
    parser.add_argument(
        "--travel-seconds",
        type=float,
        default=2.0,
        help="Seconds to pause during travelling stage when not using --guided or --navigate-cmd",
    )
    parser.add_argument(
        "--allow-synthetic-camera",
        action="store_true",
        help="Fallback to synthetic test JPEG if no physical camera is attached",
    )
    parser.add_argument("--once", action="store_true", help="Poll once and exit")

    args = parser.parse_args()
    if not args.token:
        print("Error: --token or CAMPUSCARE_DEVICE_TOKEN is required.", file=sys.stderr)
        return 1

    return run_client(
        base_url=args.server.rstrip("/"),
        token=args.token,
        poll_seconds=args.poll_seconds,
        frames_count=args.frames,
        guided=args.guided,
        allow_synthetic=args.allow_synthetic_camera,
        navigate_cmd=args.navigate_cmd.strip(),
        travel_seconds=max(0.0, args.travel_seconds),
        once=args.once,
    )


if __name__ == "__main__":
    raise SystemExit(main())

