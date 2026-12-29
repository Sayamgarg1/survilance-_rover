import io
import time
import math
import random
import threading
import logging
from PIL import Image, ImageDraw
from typing import Tuple, Optional, Dict, Any

from config import (
    RTSP_AUTH_URL, RTSP_BASE_URL,
    TARGET_FPS, STREAM_WIDTH, STREAM_HEIGHT, JPEG_QUALITY
)
from detection_engine import detection_engine
from gpio_controller import siren_controller
from gps_tracker import gps_tracker

logger = logging.getLogger("VideoStreamer")

class VideoStreamer:
    """
    High-Performance Zero-Lag RTSP Video Streamer and Campus Vision Pipeline.
    Architecture:
    1. RTSP Grabber Thread: Uses 'nobuffer' & 'low_delay' flags to flush stale packets.
       Buffer depth is strictly 1 frame to ensure real-time latency (< 80ms).
    2. Vision Inference Thread: Runs Fire & Garbage detection asynchronously at target FPS.
       Pre-encodes annotated JPEG bytes into a thread-safe buffer.
    3. HTTP Generator: Serves pre-encoded JPEG bytes instantly without CPU bottleneck.
    """
    def __init__(self, rtsp_url: str = RTSP_AUTH_URL, width: int = STREAM_WIDTH, height: int = STREAM_HEIGHT):
        self.rtsp_url = rtsp_url
        self.width = width
        self.height = height
        self.lock = threading.Lock()

        # Frame buffers
        self.latest_raw_frame = None
        self.latest_annotated_jpeg = None
        self.latest_timestamp = time.time()
        self.source = "INITIALIZING"
        self.is_rtsp_connected = False
        self.fps_actual = 0.0
        self.reconnect_requested = False
        self.frame_event = threading.Event()

        # Test scenario injection (Fire, Bench, Garbage)
        self.simulated_scenario = None
        self.simulated_scenario_expires = 0.0

        # Capture decision hook (injected from capture_decision_engine)
        self.capture_processor = None

        self.running = True

        # Start Capture Worker Thread
        self.capture_thread = threading.Thread(target=self._rtsp_capture_loop, daemon=True)
        self.capture_thread.start()

        # Start Asynchronous Vision Inference Thread
        self.vision_thread = threading.Thread(target=self._vision_inference_loop, daemon=True)
        self.vision_thread.start()

    def set_capture_processor(self, processor_func):
        """Register the capture decision engine callback."""
        self.capture_processor = processor_func

    def _try_open_rtsp(self):
        """Open RTSP stream using ultra-low latency FFmpeg flags."""
        try:
            import av
            options = {
                "rtsp_transport": "tcp",
                "fflags": "nobuffer",
                "flags": "low_delay",
                "max_delay": "0",
                "probesize": "32",
                "analyzeduration": "0",
                "sync": "ext",
                "stimeout": "1500000",  # 1.5s timeout
                "buffer_size": "102400"
            }
            container = av.open(self.rtsp_url, options=options)
            logger.info("Successfully connected to low-latency RTSP stream at " + RTSP_BASE_URL)
            return container
        except Exception as e:
            logger.debug(f"RTSP connect failed: {e}")
            return None

    def _rtsp_capture_loop(self):
        """Dedicated zero-buffer RTSP grabber thread."""
        while self.running:
            container = self._try_open_rtsp()

            if container:
                self.is_rtsp_connected = True
                self.source = "RTSP Camera (Live Zero-Lag)"
                try:
                    for frame in container.decode(video=0):
                        if not self.running or self.reconnect_requested:
                            self.reconnect_requested = False
                            break

                        img = frame.to_image().convert("RGB")
                        if img.size != (self.width, self.height):
                            img = img.resize((self.width, self.height), Image.Resampling.BILINEAR)

                        now = time.time()
                        with self.lock:
                            # Always overwrite with freshest frame (Zero buffer lag)
                            self.latest_raw_frame = img
                            self.latest_timestamp = now
                        self.frame_event.set()

                except Exception as e:
                    logger.warning(f"RTSP stream dropped: {e}")
                finally:
                    try:
                        container.close()
                    except Exception:
                        pass
                    self.is_rtsp_connected = False

            # Fallback to Campus Rover Simulator while waiting for RTSP
            self.source = "Rover Camera Simulator (Auto-connecting to RTSP)"
            sim_tick = 0
            sim_interval = 1.0 / TARGET_FPS

            while self.running and not self.is_rtsp_connected:
                loop_start = time.time()

                # Try RTSP reconnect every 4 seconds or on user button click
                if self.reconnect_requested or (sim_tick % (TARGET_FPS * 4) == 0):
                    self.reconnect_requested = False
                    test_c = self._try_open_rtsp()
                    if test_c:
                        try:
                            test_c.close()
                        except Exception:
                            pass
                        break

                sim_frame = self._generate_simulated_frame(sim_tick)
                sim_tick += 1

                with self.lock:
                    self.latest_raw_frame = sim_frame
                    self.latest_timestamp = loop_start
                self.frame_event.set()

                elapsed = time.time() - loop_start
                time.sleep(max(0.01, sim_interval - elapsed))

    def _vision_inference_loop(self):
        """
        Asynchronous Vision Pipeline:
        Runs Fire & Garbage detection on freshest raw frame, evaluates capture rules,
        and pre-encodes the annotated frame to JPEG for zero-latency HTTP streaming.
        """
        fps_counter = 0
        fps_timer = time.time()
        interval = 1.0 / TARGET_FPS

        while self.running:
            start_t = time.time()

            raw_img = None
            with self.lock:
                if self.latest_raw_frame is not None:
                    raw_img = self.latest_raw_frame.copy()

            if raw_img is None:
                time.sleep(0.04)
                continue

            # 1. Fetch live GPS Telemetry
            gps_info = gps_tracker.get_position()

            # 2. Run Multi-Model Detection (Fire & Garbage only)
            detections = detection_engine.detect(raw_img)

            # 3. Calculate Sharpness
            sharpness = detection_engine.calculate_sharpness(raw_img)

            # 4. Check Capture Rules & Fire Siren
            if self.capture_processor:
                try:
                    self.capture_processor(
                        raw_frame=raw_img,
                        detections=detections,
                        sharpness=sharpness,
                        gps_info=gps_info,
                        annotate_func=detection_engine.annotate_frame
                    )
                except Exception as e:
                    logger.error(f"Error in capture decision: {e}")

            # 5. Annotate frame with Bounding Boxes & HUD
            annotated_frame = detection_engine.annotate_frame(
                img=raw_img,
                detections=detections,
                gps_info=gps_info,
                siren_status=siren_controller.status
            )

            # 6. Pre-encode to JPEG (quality=72 for fast transfer)
            buf = io.BytesIO()
            annotated_frame.save(buf, format="JPEG", quality=JPEG_QUALITY, optimize=False)
            jpeg_bytes = buf.getvalue()

            with self.lock:
                self.latest_annotated_jpeg = jpeg_bytes

            fps_counter += 1
            now = time.time()
            if now - fps_timer >= 1.0:
                self.fps_actual = round(fps_counter / (now - fps_timer), 1)
                fps_counter = 0
                fps_timer = now

            elapsed = time.time() - start_t
            if elapsed < interval:
                time.sleep(interval - elapsed)

    def _generate_simulated_frame(self, tick: int) -> Image.Image:
        """Generate realistic campus rover scene with perspective and objects."""
        img = Image.new("RGB", (self.width, self.height), color=(135, 175, 215))
        draw = ImageDraw.Draw(img)

        horizon_y = int(self.height * 0.42)
        # Corridor pavement
        draw.rectangle([(0, horizon_y), (self.width, self.height)], fill=(95, 105, 110))
        # Side grass lawns
        draw.polygon([(0, horizon_y), (int(self.width * 0.2), horizon_y), (0, self.height)], fill=(45, 95, 45))
        draw.polygon([(int(self.width * 0.8), horizon_y), (self.width, horizon_y), (self.width, self.height)], fill=(45, 95, 45))

        # College building in background
        draw.rectangle([(int(self.width * 0.15), horizon_y - 80), (int(self.width * 0.85), horizon_y)], fill=(185, 175, 160))
        for wx in range(int(self.width * 0.2), int(self.width * 0.8), 50):
            draw.rectangle([(wx, horizon_y - 60), (wx + 30, horizon_y - 20)], fill=(70, 95, 120))

        # Check for active simulated scenario (Fire, Bench, Garbage)
        active_scenario = self.simulated_scenario
        if time.time() > self.simulated_scenario_expires:
            active_scenario = None
            cycle_phase = (tick // 140) % 3
            if cycle_phase == 1:
                active_scenario = "garbage"
            elif cycle_phase == 2:
                active_scenario = "bench"

        if active_scenario == "fire":
            fx = int(self.width * 0.52 + 8 * math.sin(tick * 0.15))
            fy = int(self.height * 0.62)
            for layer, col in enumerate([(255, 60, 0), (255, 140, 0), (255, 230, 20)]):
                rad = 38 - layer * 9 + int(6 * math.sin(tick * 0.4 + layer))
                draw.ellipse([(fx - rad, fy - rad - layer * 8), (fx + rad, fy + rad)], fill=col)

        elif active_scenario == "garbage":
            gx, gy = int(self.width * 0.45), int(self.height * 0.68)
            draw.rectangle([(gx, gy), (gx + 40, gy + 18)], fill=(60, 140, 220))
            draw.rectangle([(gx + 40, gy + 4), (gx + 46, gy + 14)], fill=(20, 60, 160))
            draw.polygon([(gx - 25, gy + 10), (gx + 5, gy + 5), (gx - 5, gy + 26)], fill=(220, 40, 40))

        elif active_scenario == "bench":
            bx, by = int(self.width * 0.58), int(self.height * 0.54)
            draw.rectangle([(bx, by), (bx + 110, by + 22)], fill=(160, 95, 45))
            draw.polygon([(bx - 10, by + 30), (bx + 100, by + 30), (bx + 120, by + 46), (bx + 10, by + 46)], fill=(140, 80, 35))
            draw.rectangle([(bx, by + 22), (bx + 14, by + 68)], fill=(170, 170, 165))
            draw.rectangle([(bx + 85, by + 22), (bx + 99, by + 68)], fill=(170, 170, 165))

        ts_str = time.strftime("%Y-%m-%d %H:%M:%S")
        draw.text((12, 12), f"ROVER VISION | {ts_str}", fill=(240, 240, 240))
        return img

    def get_annotated_jpeg(self) -> Optional[bytes]:
        """Fetch the latest pre-encoded annotated JPEG frame instantaneously."""
        with self.lock:
            return self.latest_annotated_jpeg

    def inject_scenario(self, scenario: str, duration_sec: float = 8.0):
        """Inject test scenarios (fire, bench, garbage) from web UI."""
        self.simulated_scenario = scenario
        self.simulated_scenario_expires = time.time() + duration_sec
        logger.info(f"Injected test scenario: {scenario} for {duration_sec}s")

    def trigger_reconnect(self):
        """User clicked 'Reconnect RTSP' in web UI."""
        self.reconnect_requested = True

    def get_stream_status(self) -> Dict[str, Any]:
        """Return real-time stream status."""
        return {
            "source": self.source,
            "is_rtsp_connected": self.is_rtsp_connected,
            "rtsp_url": RTSP_BASE_URL,
            "target_fps": TARGET_FPS,
            "actual_fps": self.fps_actual,
            "resolution": f"{self.width}x{self.height}",
            "active_scenario": self.simulated_scenario if time.time() < self.simulated_scenario_expires else None
        }

# Global singleton
video_streamer = VideoStreamer()
