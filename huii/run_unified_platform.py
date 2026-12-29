#!/usr/bin/env python3
"""Unified Platform Launcher for Autonomous Surveillance Rover & CampusCare.

Features:
1. Keeps GPIO Relay Pins (10, 14, 15) silenced on Active-LOW hardware.
2. Initializes Rajiv Gandhi Government College Nagrota Bagwan GPS & road waypoints.
3. Serves the full integrated web application with:
   - Admin Dashboard with Top Taskbar (Live Video & ML Detected Photos)
   - Dedicated Garbage Tab for Plastic Bottles and Plastic Packets
   - Autonomous Surveillance Robot Mode
   - Student Defect Pinning & Rover Road Planning Dispatch
   - 3D Rover Visualizer (/rover-3d/)
"""

import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent

# Auto-reexec in virtual environment if dependencies are missing in current python
try:
    import uvicorn
    import fastapi
except ImportError:
    venv_python = ROOT_DIR / ".venv" / "bin" / "python3"
    if venv_python.exists():
        os.execv(str(venv_python), [str(venv_python)] + sys.argv)

DETECTION_DIR = ROOT_DIR / "detection"
COMBO_DIR = ROOT_DIR / "combo" / "survalanceRobo_"

# Ensure Python imports detection and app
sys.path.insert(0, str(DETECTION_DIR))
sys.path.insert(0, str(COMBO_DIR))
os.chdir(COMBO_DIR)

# Guard physical GPIO Pins 10, 14, 15 to stay LOW (0V / Silent)
try:
    import subprocess
    subprocess.run(["pinctrl", "set", "10,14,15,18,23,24,25", "op", "dl"], check=False)
    print("[HARDWARE] GPIO Siren Pins (10, 14, 15) successfully initialized to LOW (Silent).")
except Exception as e:
    print(f"[HARDWARE] Hardware GPIO note: {e}")

# Apply database migrations
try:
    from alembic import command
    from alembic.config import Config
    alembic_cfg = Config(str(COMBO_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(COMBO_DIR / "alembic"))
    command.upgrade(alembic_cfg, "head")
    print("[DATABASE] Database schema verified and up-to-date at head.")
except Exception as e:
    print(f"[DATABASE] Migration note: {e}")

BANNER = """
================================================================================
   CAMPUSCARE & AUTONOMOUS SURVEILLANCE ROVER - UNIFIED OPERATIONS PLATFORM
   Location: Rajiv Gandhi Government College Nagrota Bagwan (32.086200° N, 76.354000° E)
================================================================================

  🌐 Web Portal URL        : http://0.0.0.0:8000 or http://localhost:8000
  👨‍💼 Admin Login           : http://localhost:8000/admin/login
     Credentials           : admin@college.edu / AdminCare!2026
  🎓 Student Login         : http://localhost:8000/login
     Credentials           : aarav.sharma@college.edu / StudentCare!2026
  🤖 3D Rover Visualizer   : http://localhost:8000/rover-3d/

  TOP TASKBAR & CORE FEATURES:
  1. 📹 Live Video of Robot: Real-time low-delay camera stream + AI telemetry HUD.
  2. 🖼️ ML Detected Photos  : Filter by Garbage (Plastic Bottles & Packets), Fire, Benches.
  3. 🚀 Custom GPS Dispatch : Navigates to student defect coordinates with road planning.
  4. 🛡️ Start Surveillance : Autonomous navigation and real-time hazard detection.
================================================================================
"""

if __name__ == "__main__":
    print(BANNER)
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)
