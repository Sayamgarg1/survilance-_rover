import os
import time
import signal
import logging
import threading
import subprocess
from typing import Dict, Any, Optional, Tuple

from config import (
    CAMERA_SPEAKER_RTSP_URL, CAMERA_SPEAKER_RAW_URL,
    CAMERA_HOST, CAMERA_PORT, CAMERA_SPEAKER_PATH,
    FIRE_ALERT_AUDIO_RTSP, FIRE_ALERT_AUDIO_RAW, FIRE_ALERT_AUDIO_WEB,
    FIRE_ALERT_AUDIO_STANDARD, FIRE_ALERT_VOLUME,
    BLUETOOTH_SPEAKER_NAME, BLUETOOTH_SPEAKER_MAC, BLUETOOTH_SPEAKER_ENABLED,
    BASE_DIR
)

logger = logging.getLogger("CameraSpeaker")

# Ensure user runtime dir is set for PipeWire/WirePlumber communication
_UID = os.getuid()
if "XDG_RUNTIME_DIR" not in os.environ:
    os.environ["XDG_RUNTIME_DIR"] = f"/run/user/{_UID}"

class CameraSpeakerController:
    """
    Controller for Bluetooth Speaker and Alert Audio System.
    1. Primary Audio Channel: Streams the user's voice alert sound ("Aag")
       directly to the connected Bluetooth Speaker ("Mini boost 4") via PipeWire / WirePlumber
       with automatic sink targeting and volume boosting (100%).
    2. Continuous Alert Loop: When fire is detected, continuously repeats the voice alert
       with sub-second intervals until silenced or closed.
    3. Immediate Audio Close: Instantly terminates playback processes on demand via UI or API.
    4. Auto-Reconnect: Verifies and restores Bluetooth connection if dropped.
    5. Secondary Backchannel: Also supports RTSP backchannel to IP cameras if present.
    """
    def __init__(
        self,
        bluetooth_speaker_name: str = BLUETOOTH_SPEAKER_NAME,
        bluetooth_speaker_mac: str = BLUETOOTH_SPEAKER_MAC,
        rtsp_target_url: str = CAMERA_SPEAKER_RTSP_URL,
        audio_file_rtsp: str = FIRE_ALERT_AUDIO_RTSP,
        audio_file_local: str = FIRE_ALERT_AUDIO_STANDARD
    ):
        self.bluetooth_speaker_name = bluetooth_speaker_name
        self.bluetooth_speaker_mac = bluetooth_speaker_mac
        self.rtsp_target_url = rtsp_target_url
        self.audio_file_rtsp = audio_file_rtsp
        self.audio_file_local = audio_file_local
        self.lock = threading.Lock()

        # Operational state: "STANDBY", "SPEAKING", "MUTED", "TESTING", "OFFLINE"
        self.status = "STANDBY"
        self.is_looping = False
        self.last_trigger_time: Optional[str] = None
        self.trigger_reason: Optional[str] = None

        self.bluetooth_loop_thread: Optional[threading.Thread] = None
        self.rtsp_loop_thread: Optional[threading.Thread] = None
        self.test_thread: Optional[threading.Thread] = None

        self.local_audio_proc: Optional[subprocess.Popen] = None
        self.active_proc: Optional[subprocess.Popen] = None
        self.loop_count = 0

        # Cached bluetooth sink info
        self._bt_sink_node: Optional[str] = None
        self._bt_sink_desc: Optional[str] = None
        self._last_bt_check = 0.0

    def _get_env(self) -> Dict[str, str]:
        """Return environment dictionary guaranteed to have XDG_RUNTIME_DIR set."""
        env = dict(os.environ)
        if "XDG_RUNTIME_DIR" not in env:
            env["XDG_RUNTIME_DIR"] = f"/run/user/{_UID}"
        return env

    def check_and_reconnect_bluetooth(self) -> bool:
        """
        Check if the configured Bluetooth speaker is currently connected.
        If not, attempt connection via bluetoothctl.
        """
        try:
            res = subprocess.run(
                ["bluetoothctl", "info", self.bluetooth_speaker_mac],
                capture_output=True,
                text=True,
                timeout=2.0
            )
            if "Connected: yes" in res.stdout:
                return True

            logger.info(f"Bluetooth speaker {self.bluetooth_speaker_name} ({self.bluetooth_speaker_mac}) disconnected. Attempting reconnect...")
            subprocess.run(
                ["bluetoothctl", "connect", self.bluetooth_speaker_mac],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=4.0
            )
            time.sleep(1.0)

            res2 = subprocess.run(
                ["bluetoothctl", "info", self.bluetooth_speaker_mac],
                capture_output=True,
                text=True,
                timeout=2.0
            )
            connected = "Connected: yes" in res2.stdout
            if connected:
                logger.info(f"Bluetooth speaker {self.bluetooth_speaker_name} reconnected successfully.")
            return connected
        except Exception as e:
            logger.debug(f"Bluetooth check error: {e}")
            return False

    def find_bluetooth_sink(self) -> Tuple[Optional[str], Optional[str]]:
        """
        Inspect PipeWire sinks to locate the active Bluetooth audio sink node.
        Also configures the sink to default and boosts volume to max (1.0).
        """
        now = time.time()
        if self._bt_sink_node and (now - self._last_bt_check < 4.0):
            return self._bt_sink_node, self._bt_sink_desc

        env = self._get_env()
        try:
            res = subprocess.run(
                ["pw-dump"],
                env=env,
                capture_output=True,
                text=True,
                timeout=3.0
            )
            if res.returncode == 0:
                import json
                items = json.loads(res.stdout)
                for item in items:
                    props = item.get("info", {}).get("props", {})
                    if props.get("media.class") == "Audio/Sink":
                        node_name = props.get("node.name", "")
                        desc = props.get("node.description", "")
                        is_bt = (
                            props.get("device.api") == "bluez5" or
                            "bluez" in node_name or
                            self.bluetooth_speaker_name.lower() in desc.lower()
                        )
                        if is_bt:
                            sink_id = item.get("id")
                            # Boost volume to 100% and set as default sink
                            try:
                                subprocess.run(
                                    ["wpctl", "set-volume", str(sink_id), str(FIRE_ALERT_VOLUME)],
                                    env=env,
                                    stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL,
                                    timeout=1.0
                                )
                                subprocess.run(
                                    ["wpctl", "set-default", str(sink_id)],
                                    env=env,
                                    stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL,
                                    timeout=1.0
                                )
                            except Exception:
                                pass

                            self._bt_sink_node = node_name
                            self._bt_sink_desc = desc or self.bluetooth_speaker_name
                            self._last_bt_check = now
                            return self._bt_sink_node, self._bt_sink_desc

        except Exception as e:
            logger.debug(f"Error querying PipeWire sinks: {e}")

        self._bt_sink_node = None
        self._bt_sink_desc = None
        return None, None

    def reconnect_bluetooth(self) -> Dict[str, Any]:
        """Force reconnect Bluetooth speaker and re-scan PipeWire sinks."""
        self.check_and_reconnect_bluetooth()
        node, desc = self.find_bluetooth_sink()
        return {
            "success": bool(node),
            "speaker_name": desc or self.bluetooth_speaker_name,
            "sink_node": node,
            "status": self.get_status()
        }

    def start_fire_alert_loop(self, reason: str = "Fire Detected on Camera") -> Dict[str, Any]:
        """
        Start playing the fire alert voice ("Aag") in a continuous loop through
        the connected Bluetooth speaker and rover hardware.
        """
        with self.lock:
            self.last_trigger_time = time.strftime("%Y-%m-%d %H:%M:%S")
            self.trigger_reason = reason

            if self.is_looping and self.status == "SPEAKING":
                logger.info(f"Bluetooth speaker alert is already looping ({reason}).")
                return self.get_status()

            logger.warning(f"🚨 STARTING BLUETOOTH SPEAKER FIRE ALERT VOICE LOOP: {reason}")
            self.is_looping = True
            self.status = "SPEAKING"
            self.loop_count = 0

            # Clean any hanging process
            self._terminate_proc_locked()

            # Ensure Bluetooth speaker is connected
            self.check_and_reconnect_bluetooth()
            self.find_bluetooth_sink()

            # 1. Spawn primary Bluetooth speaker audio loop thread
            self.bluetooth_loop_thread = threading.Thread(
                target=self._run_bluetooth_audio_loop,
                daemon=True,
                name="RoverBluetoothSpeakerThread"
            )
            self.bluetooth_loop_thread.start()

            # 2. Spawn optional RTSP backchannel loop thread
            self.rtsp_loop_thread = threading.Thread(
                target=self._run_rtsp_speaker_loop,
                daemon=True,
                name="CameraSpeakerRTSPThread"
            )
            self.rtsp_loop_thread.start()

        return self.get_status()

    def stop_fire_alert_loop(self) -> Dict[str, Any]:
        """
        Immediately stop/silence the voice alert on the Bluetooth speaker.
        (Triggered by the UI 'Audio Close' button or siren reset).
        """
        with self.lock:
            logger.info("🛑 STOPPING AUDIO ALERT (Audio Close requested).")
            self.is_looping = False
            self.status = "STANDBY"
            self._terminate_proc_locked()

        return self.get_status()

    def mute_audio(self) -> Dict[str, Any]:
        """Mute the audio alert without resetting system states."""
        with self.lock:
            self.is_looping = False
            self.status = "MUTED"
            self._terminate_proc_locked()
        return self.get_status()

    def test_camera_speaker(self, duration_sec: float = 3.5) -> Dict[str, Any]:
        """
        Play a short test pulse of the user voice alert ("Aag") on the Bluetooth speaker
        to verify volume and connectivity.
        """
        with self.lock:
            if self.is_looping and self.status == "SPEAKING":
                return self.get_status()

            self.status = "TESTING"
            self._terminate_proc_locked()

            def _test_worker():
                logger.info("Testing Bluetooth speaker voice alert...")
                self.check_and_reconnect_bluetooth()
                node, _ = self.find_bluetooth_sink()

                start_time = time.time()
                while time.time() - start_time < duration_sec:
                    with self.lock:
                        if self.status != "TESTING":
                            break
                    proc = self._play_single_voice_alert(target_node=node)
                    if proc:
                        with self.lock:
                            self.local_audio_proc = proc
                        try:
                            proc.wait(timeout=2.0)
                        except Exception:
                            pass
                    time.sleep(0.3)

                with self.lock:
                    if self.status == "TESTING":
                        self.status = "STANDBY"
                    self.local_audio_proc = None
                    self.active_proc = None

            self.test_thread = threading.Thread(target=_test_worker, daemon=True)
            self.test_thread.start()

        return self.get_status()

    def _terminate_proc_locked(self):
        """Cleanly terminate running audio player processes."""
        for p_name in ("local_audio_proc", "active_proc"):
            proc = getattr(self, p_name)
            if proc is not None:
                try:
                    proc.terminate()
                    try:
                        proc.wait(timeout=0.4)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                except Exception as e:
                    logger.debug(f"Error terminating {p_name}: {e}")
                finally:
                    setattr(self, p_name, None)

    def _get_target_audio_file(self) -> str:
        """Choose best audio file: standard WAV (44.1kHz stereo PCM) or raw MP3."""
        if os.path.exists(self.audio_file_local):
            return self.audio_file_local
        if os.path.exists(FIRE_ALERT_AUDIO_RAW):
            return FIRE_ALERT_AUDIO_RAW
        return self.audio_file_rtsp

    def _play_single_voice_alert(self, target_node: Optional[str] = None) -> Optional[subprocess.Popen]:
        """
        Play a single cycle of the voice alert sound.
        Directly targets the Bluetooth speaker sink via PipeWire pw-play with fallbacks.
        """
        target_file = self._get_target_audio_file()
        if not os.path.exists(target_file):
            logger.error(f"Voice alert audio file not found: {target_file}")
            return None

        env = self._get_env()

        # Method 1: pw-play explicitly targeting Bluetooth Sink Node
        if target_node:
            try:
                return subprocess.Popen(
                    ["pw-play", "--target", target_node, target_file],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
            except Exception as e:
                logger.debug(f"pw-play with target failed: {e}")

        # Method 2: pw-play default sink (which WirePlumber routes to Bluetooth)
        try:
            return subprocess.Popen(
                ["pw-play", target_file],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
        except Exception as e:
            logger.debug(f"pw-play default failed: {e}")

        # Method 3: ffplay
        try:
            return subprocess.Popen(
                ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", target_file],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
        except Exception:
            pass

        # Method 4: cvlc
        try:
            return subprocess.Popen(
                ["cvlc", "--play-and-exit", target_file],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
        except Exception:
            pass

        # Method 5: aplay
        try:
            return subprocess.Popen(
                ["aplay", target_file],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
        except Exception:
            pass

        return None

    def _run_bluetooth_audio_loop(self):
        """
        Continuous worker loop: streams the voice alert ("Aag") to the
        Bluetooth speaker repeatedly until stopped.
        """
        logger.info(f"Bluetooth speaker alert worker active. Speaker: {self.bluetooth_speaker_name}")

        while self.is_looping:
            node, _ = self.find_bluetooth_sink()
            proc = self._play_single_voice_alert(target_node=node)

            if proc is None:
                time.sleep(0.5)
                continue

            with self.lock:
                if not self.is_looping:
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    break
                self.local_audio_proc = proc
                self.loop_count += 1

            try:
                proc.wait()
            except Exception:
                pass

            # Pause 0.3s between voice alert repetitions
            if self.is_looping:
                time.sleep(0.3)

        logger.info("Bluetooth speaker alert worker exited.")

    def _run_rtsp_speaker_loop(self):
        """Secondary background thread: streams backchannel audio to CP PLUS camera if reachable."""
        if not os.path.exists(self.audio_file_rtsp):
            return

        while self.is_looping:
            cmd = [
                "ffmpeg",
                "-re",
                "-stream_loop", "-1",
                "-i", self.audio_file_rtsp,
                "-acodec", "copy",
                "-rtsp_transport", "tcp",
                "-f", "rtsp",
                self.rtsp_target_url
            ]

            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )

                with self.lock:
                    if not self.is_looping:
                        proc.terminate()
                        proc.wait()
                        break
                    self.active_proc = proc

                proc.wait()
            except Exception:
                pass

            if self.is_looping:
                time.sleep(0.8)

    def get_status(self) -> Dict[str, Any]:
        """Structured dictionary of current Bluetooth speaker and alert state."""
        node, desc = self.find_bluetooth_sink()
        speaker_desc = desc or self.bluetooth_speaker_name

        return {
            "status": self.status,
            "is_looping": self.is_looping,
            "speaker_type": "Bluetooth Wireless Speaker",
            "speaker_name": f"{speaker_desc} (Bluetooth)",
            "bluetooth_speaker": speaker_desc,
            "bluetooth_mac": self.bluetooth_speaker_mac,
            "bluetooth_connected": bool(node),
            "bluetooth_node": node or "default",
            "volume": f"{int(FIRE_ALERT_VOLUME * 100)}%",
            "speaker_target": f"Bluetooth: {speaker_desc} | RTSP: rtsp://{CAMERA_HOST}:{CAMERA_PORT}{CAMERA_SPEAKER_PATH}",
            "audio_alert_clip": "User Voice Alert ('AAG' Fire Alert Loop)",
            "audio_file": self._get_target_audio_file(),
            "web_audio_url": FIRE_ALERT_AUDIO_WEB,
            "last_trigger_time": self.last_trigger_time,
            "trigger_reason": self.trigger_reason,
            "loop_count": self.loop_count,
            "connected": True
        }

# Global singleton
camera_speaker = CameraSpeakerController()
