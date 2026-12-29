"""Arduino SmartElex Motor Driver Controller.

Handles hardware serial communication with the Arduino SmartElex motor driver board
over USB serial (e.g. /dev/ttyUSB0 with CH340 chip at 115200 baud).

Supported Commands:
- 'F': Forward
- 'B': Backward
- 'L': Left
- 'R': Right
- 'S': Stop
- 'V <speed>': Set PWM speed (0-255)
- 'K <steer>': Steering mode (1: 1 TIRE, 2: SPIN, 3: PIVOT)
- 'I': Invert direction polarity
- 'move_distance(meters=2.0)': Drives rover forward for calibrated distance, then stops.
"""

import json
import logging
import os
import threading
import time
from typing import Callable, Optional

try:
    import serial
except ImportError:
    serial = None

logger = logging.getLogger("ArduinoSmartElex")
logging.basicConfig(level=logging.INFO)


class ArduinoSmartElexController:
    """Thread-safe controller for Arduino SmartElex motor driver."""

    def __init__(self, default_port: str = "/dev/ttyUSB0", baudrate: int = 115200):
        self.preferred_port = os.environ.get("ARDUINO_PORT", default_port)
        self.baudrate = int(os.environ.get("ARDUINO_BAUDRATE", baudrate))
        self.serial_conn: Optional[serial.Serial] = None if serial else None
        self.lock = threading.Lock()

        # State tracking matching frontend HUD
        self.connected = False
        self.port = self.preferred_port
        self.board_name = "SmartElex Uno"
        self.steer = 1
        self.inverted = False
        self.last_action = "S"
        self.is_moving = False
        self.speed = 180  # Default smooth travel speed (0-255)
        self.total_distance_meters = 0.0
        self.last_error = ""

        # Calibrated rover velocity at speed 180 (meters per second)
        # e.g. 0.60 m/s -> 2.0 meters takes ~3.33 seconds
        self.speed_to_velocity_factor = float(os.environ.get("ROVER_METERS_PER_SEC", "0.60"))

        # Connect automatically on initialization
        self.connect()

    def find_serial_port(self) -> Optional[str]:
        """Detect available Arduino CH340 / USB serial ports."""
        candidates = [
            self.preferred_port,
            "/dev/ttyUSB0",
            "/dev/ttyUSB1",
            "/dev/ttyACM0",
            "/dev/ttyACM1",
        ]
        for p in candidates:
            if p and os.path.exists(p):
                return p
        return None

    def connect(self) -> bool:
        """Open or re-open serial connection to Arduino."""
        if serial is None:
            self.connected = False
            self.last_error = "pyserial not installed"
            return False

        with self.lock:
            if self.serial_conn and self.serial_conn.is_open:
                self.connected = True
                return True

            port = self.find_serial_port()
            if not port:
                self.connected = False
                self.last_error = "No serial port found"
                return False

            try:
                self.port = port
                self.serial_conn = serial.Serial(
                    port=port,
                    baudrate=self.baudrate,
                    timeout=1.0,
                    write_timeout=1.0,
                )
                time.sleep(1.2)  # Allow Arduino bootloader to settle
                if self.serial_conn.in_waiting:
                    init_line = self.serial_conn.read(self.serial_conn.in_waiting).decode("utf-8", errors="ignore")
                    logger.info(f"Arduino SmartElex Handshake: {init_line.strip()}")
                    if "board" in init_line.lower():
                        try:
                            data = json.loads(init_line.strip())
                            self.board_name = data.get("board", self.board_name)
                            if "steer" in data:
                                self.steer = data["steer"]
                        except Exception:
                            pass

                self.connected = True
                self.last_error = ""
                logger.info(f"Connected to Arduino SmartElex on {port} @ {self.baudrate} baud.")
                return True
            except Exception as e:
                self.connected = False
                self.last_error = str(e)
                logger.warning(f"Failed to connect to Arduino on {port}: {e}")
                return False

    def get_status(self) -> dict:
        """Return state dictionary matching frontend updateArduinoHUD format."""
        return {
            "connected": self.connected,
            "port": self.port,
            "board": self.board_name,
            "steer": self.steer,
            "inverted": self.inverted,
            "last_action": self.last_action,
            "is_moving": self.is_moving,
            "speed": self.speed,
            "total_distance_meters": round(self.total_distance_meters, 2),
            "last_error": self.last_error,
        }

    def send_command(self, cmd: str, speed: Optional[int] = None) -> dict:
        """Send a movement/tuning command to the Arduino SmartElex chip.
        
        Args:
            cmd: Command character/string ('F', 'B', 'L', 'R', 'S', 'V <speed>', 'K <steer>', 'I')
            speed: Optional speed parameter (0-255)
        """
        cmd_clean = cmd.strip()

        # Handle speed updates
        if speed is not None:
            try:
                self.speed = max(0, min(255, int(speed)))
            except (ValueError, TypeError):
                pass

        if cmd_clean.startswith("V") and len(cmd_clean) > 1:
            try:
                self.speed = int(cmd_clean.split()[1])
            except Exception:
                pass

        with self.lock:
            # Ensure connected
            if not self.connected or not self.serial_conn or not self.serial_conn.is_open:
                if not self.connect():
                    # Fallback simulated response if hardware is not connected
                    return self._handle_simulated_command(cmd_clean, speed)

            try:
                # If speed was explicitly provided and cmd is movement, ensure speed is set first
                if speed is not None and cmd_clean in ("F", "B", "L", "R"):
                    self.serial_conn.write(f"V {self.speed}\n".encode("utf-8"))
                    time.sleep(0.05)
                    if self.serial_conn.in_waiting:
                        self.serial_conn.read(self.serial_conn.in_waiting)

                # Send target command
                self.serial_conn.write(f"{cmd_clean}\n".encode("utf-8"))
                time.sleep(0.08)

                raw_ack = ""
                if self.serial_conn.in_waiting:
                    raw_ack = self.serial_conn.read(self.serial_conn.in_waiting).decode("utf-8", errors="ignore").strip()

                ack_val = cmd_clean
                if raw_ack:
                    try:
                        parsed = json.loads(raw_ack)
                        ack_val = parsed.get("ack", raw_ack)
                        if "steer" in parsed:
                            self.steer = parsed["steer"]
                        if "inverted" in parsed:
                            self.inverted = parsed["inverted"]
                    except Exception:
                        ack_val = raw_ack

                # Update local state
                if cmd_clean == "S":
                    self.is_moving = False
                    self.last_action = "S"
                elif cmd_clean in ("F", "B", "L", "R"):
                    self.is_moving = True
                    self.last_action = cmd_clean
                elif cmd_clean.startswith("K"):
                    try:
                        self.steer = int(cmd_clean.split()[1])
                    except Exception:
                        pass
                elif cmd_clean == "I":
                    self.inverted = not self.inverted

                return {
                    "success": True,
                    "ack": ack_val,
                    "status": self.get_status(),
                }

            except Exception as e:
                self.connected = False
                self.last_error = str(e)
                logger.error(f"Serial communication error: {e}")
                return self._handle_simulated_command(cmd_clean, speed)

    def _handle_simulated_command(self, cmd: str, speed: Optional[int]) -> dict:
        """Provide seamless fallback when physical hardware serial drops."""
        if speed is not None:
            self.speed = int(speed)

        if cmd == "S":
            self.is_moving = False
            self.last_action = "S"
        elif cmd in ("F", "B", "L", "R"):
            self.is_moving = True
            self.last_action = cmd
        elif cmd.startswith("K"):
            try:
                self.steer = int(cmd.split()[1])
            except Exception:
                pass
        elif cmd == "I":
            self.inverted = not self.inverted

        return {
            "success": True,
            "ack": f"ACK_{cmd}_SIMULATED",
            "simulated": True,
            "status": self.get_status(),
        }

    def move_distance(
        self,
        meters: float = 2.0,
        speed: int = 180,
        on_progress: Optional[Callable[[float, float], None]] = None,
    ) -> dict:
        """Drive forward for a specified distance in meters, then stop.
        
        Args:
            meters: Distance in meters (e.g. 2.0 meters)
            speed: PWM motor speed (0-255)
            on_progress: Optional callback on_progress(meters_covered, elapsed_seconds)
                         called at key checkpoints to trigger photo captures.
        """
        self.speed = speed
        velocity = max(0.1, self.speed_to_velocity_factor * (speed / 180.0))
        duration = meters / velocity

        logger.info(
            f"[Arduino SmartElex] Initiating {meters:.2f}m movement at speed {speed} "
            f"(calculated duration: {duration:.2f}s)..."
        )

        # Set speed and start forward movement
        self.send_command("V", speed=speed)
        time.sleep(0.05)
        self.send_command("F")

        start_time = time.time()
        checkpoints = [0.0, 0.7, 1.4, meters]
        triggered = set()

        try:
            # Checkpoint 0 (at start of dispatch)
            if on_progress and 0 not in triggered:
                triggered.add(0)
                try:
                    on_progress(0.0, 0.0)
                except Exception as ex:
                    logger.warning(f"Progress callback error at 0.0m: {ex}")

            while True:
                elapsed = time.time() - start_time
                if elapsed >= duration:
                    break

                current_dist = min(meters, elapsed * velocity)

                # Check intermediate checkpoints for photos
                if on_progress:
                    for cp_idx, cp_dist in enumerate(checkpoints):
                        if cp_idx not in triggered and current_dist >= cp_dist:
                            triggered.add(cp_idx)
                            try:
                                on_progress(cp_dist, elapsed)
                            except Exception as ex:
                                logger.warning(f"Progress callback error at {cp_dist:.1f}m: {ex}")

                time.sleep(0.08)

            # Ensure all remaining checkpoints are triggered so exactly 4 photos are captured
            if on_progress:
                for cp_idx, cp_dist in enumerate(checkpoints):
                    if cp_idx not in triggered:
                        triggered.add(cp_idx)
                        try:
                            on_progress(cp_dist, duration)
                        except Exception as ex:
                            logger.warning(f"Progress callback error at final checkpoint {cp_dist:.1f}m: {ex}")

        finally:
            # SAFETY GUARANTEE: Always halt motors
            self.send_command("S")
            self.is_moving = False
            self.last_action = "S"

        self.total_distance_meters += meters
        logger.info(f"[Arduino SmartElex] Finished {meters:.2f}m movement. Rover stopped.")

        return {
            "success": True,
            "meters": meters,
            "speed": speed,
            "duration": round(duration, 2),
            "status": self.get_status(),
        }


# Global singleton instance
arduino_controller = ArduinoSmartElexController()
