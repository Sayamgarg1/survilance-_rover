import time
import math
import serial
import threading
import logging
from typing import Dict, Any

logger = logging.getLogger("GPSTracker")

class GPSTracker:
    """
    GPS and Telemetry Tracker for Rover.
    Reads real NMEA strings from NEO-6M GPS module on serial port if available.
    Falls back gracefully to realistic campus waypoint dead-reckoning simulator.
    """
    def __init__(self, port: str = "/dev/ttyAMA0", baudrate: int = 9600):
        self.port = port
        self.baudrate = baudrate
        self.serial_conn = None
        self.is_hardware_connected = False
        self.lock = threading.Lock()

        # Campus Waypoints (Rajiv Gandhi Government College Nagrota Bagwan)
        self.waypoints = [
            {"lat": 32.086200, "lon": 76.353800, "area": "Academic Wing Pathway"},
            {"lat": 32.086550, "lon": 76.354250, "area": "Central Library Walkway & Plaza"},
            {"lat": 32.086850, "lon": 76.354600, "area": "Science & Computer Labs Block"},
            {"lat": 32.086350, "lon": 76.354900, "area": "Canteen Quadrangle & Student Center"},
            {"lat": 32.085800, "lon": 76.354300, "area": "Mechanical Workshop & Ground Perimeter"},
            {"lat": 32.085600, "lon": 76.353600, "area": "Administrative & Main Gate Corridor"}
        ]
        self.wp_index = 0
        self.wp_step = 0
        self.total_steps_per_leg = 30

        # Current telemetry state
        self.lat = self.waypoints[0]["lat"]
        self.lon = self.waypoints[0]["lon"]
        self.altitude = 760.0  # meters (Nagrota Bagwan, Kangra Valley)
        self.speed = 1.2  # km/h
        self.heading = 45.0  # degrees
        self.satellites = 8
        self.area_name = self.waypoints[0]["area"]
        self.fix_quality = 1
        
        # Rover Distance Sensors (Ultrasonic Front / Rear)
        self.obstacle_front_cm = 125.0
        self.obstacle_back_cm = 240.0
        self.rover_movement = "STOPPED"  # FORWARD, BACKWARD, LEFT, RIGHT, STOPPED
        self.drive_speed_pct = 50

        # Start background update loop
        self.running = True
        self.thread = threading.Thread(target=self._update_loop, daemon=True)
        self.thread.start()

    def _init_serial(self):
        try:
            self.serial_conn = serial.Serial(self.port, self.baudrate, timeout=1.0)
            self.is_hardware_connected = True
            logger.info(f"Connected to NEO-6M GPS on {self.port}")
        except Exception:
            self.is_hardware_connected = False
            self.serial_conn = None

    def _parse_nmea(self, line: str):
        """Parse $GPGGA or $GPRMC line."""
        try:
            if line.startswith("$GPGGA") or line.startswith("$GNGGA"):
                parts = line.split(",")
                if len(parts) > 9 and parts[2] and parts[4]:
                    raw_lat = float(parts[2])
                    lat_dir = parts[3]
                    raw_lon = float(parts[4])
                    lon_dir = parts[5]
                    fix = int(parts[6]) if parts[6] else 0
                    sats = int(parts[7]) if parts[7] else 0
                    alt = float(parts[9]) if parts[9] else self.altitude

                    # Convert DDMM.MMMM to Decimal Degrees
                    lat_deg = int(raw_lat / 100)
                    lat_min = raw_lat - (lat_deg * 100)
                    lat = lat_deg + (lat_min / 60.0)
                    if lat_dir == "S":
                        lat = -lat

                    lon_deg = int(raw_lon / 100)
                    lon_min = raw_lon - (lon_deg * 100)
                    lon = lon_deg + (lon_min / 60.0)
                    if lon_dir == "W":
                        lon = -lon

                    with self.lock:
                        self.lat = lat
                        self.lon = lon
                        self.altitude = alt
                        self.satellites = sats
                        self.fix_quality = fix
        except Exception as e:
            logger.debug(f"NMEA parsing error: {e}")

    def _update_loop(self):
        """Continually update telemetry either from serial or simulator."""
        self._init_serial()
        sim_tick = 0

        while self.running:
            if self.is_hardware_connected and self.serial_conn:
                try:
                    line = self.serial_conn.readline().decode("ascii", errors="ignore").strip()
                    if line:
                        self._parse_nmea(line)
                except Exception:
                    self.is_hardware_connected = False
            else:
                # Campus simulator smooth interpolation
                sim_tick += 1
                curr_wp = self.waypoints[self.wp_index]
                next_wp = self.waypoints[(self.wp_index + 1) % len(self.waypoints)]
                
                t = self.wp_step / float(self.total_steps_per_leg)
                new_lat = curr_wp["lat"] + (next_wp["lat"] - curr_wp["lat"]) * t
                new_lon = curr_wp["lon"] + (next_wp["lon"] - curr_wp["lon"]) * t

                # Calculate heading
                d_lat = next_wp["lat"] - curr_wp["lat"]
                d_lon = next_wp["lon"] - curr_wp["lon"]
                heading = (math.degrees(math.atan2(d_lon, d_lat)) + 360) % 360

                with self.lock:
                    self.lat = new_lat
                    self.lon = new_lon
                    self.heading = round(heading, 1)
                    self.area_name = curr_wp["area"] if t < 0.5 else next_wp["area"]
                    # Add realistic micro-variations to obstacle distance
                    self.obstacle_front_cm = max(20.0, min(350.0, 110.0 + 40.0 * math.sin(sim_tick * 0.1)))
                    self.obstacle_back_cm = max(30.0, min(350.0, 220.0 + 30.0 * math.cos(sim_tick * 0.08)))

                self.wp_step += 1
                if self.wp_step >= self.total_steps_per_leg:
                    self.wp_step = 0
                    self.wp_index = (self.wp_index + 1) % len(self.waypoints)

            time.sleep(0.5)

    def set_movement(self, direction: str, speed_pct: int = 50):
        """Update rover movement state from web control pad."""
        with self.lock:
            self.rover_movement = direction.upper()
            self.drive_speed_pct = speed_pct
            if self.rover_movement == "STOPPED":
                self.speed = 0.0
            else:
                self.speed = round((speed_pct / 100.0) * 2.5, 1)

    def get_position(self) -> Dict[str, Any]:
        """Return snapshot of current telemetry for HUD, map and captures."""
        with self.lock:
            return {
                "latitude": round(self.lat, 6),
                "longitude": round(self.lon, 6),
                "altitude": round(self.altitude, 1),
                "speed": self.speed,
                "heading": self.heading,
                "satellites": self.satellites,
                "area_name": self.area_name,
                "is_hardware_connected": self.is_hardware_connected,
                "obstacle_front_cm": round(self.obstacle_front_cm, 1),
                "obstacle_back_cm": round(self.obstacle_back_cm, 1),
                "movement": self.rover_movement,
                "speed_pct": self.drive_speed_pct
            }

# Global singleton
gps_tracker = GPSTracker()
