#!/usr/bin/env bash
# ==============================================================================
# ROVER DETECTION SYSTEM STARTUP SCRIPT
# Runs on Raspberry Pi 4B / Laptop Server
# ==============================================================================

set -e

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"
cd "$DIR"

echo "=========================================================="
echo " Starting Rover Detection System (Roadmap Compliant)"
echo "----------------------------------------------------------"
echo " Camera RTSP:  rtsp://10.174.197.94:5543/live/channel1 (Zero-Lag Sub-stream)"
echo " Credentials:  Username=admin, Password=saksham929"
echo " Siren Relay:  Raspberry Pi GPIO Pins 10 & 14"
echo " Web UI Host:  http://0.0.0.0:5000"
echo "=========================================================="

# Ensure directories exist
mkdir -p data captures/raw captures/annotated models

# Launch Flask Server
exec python3 app.py
