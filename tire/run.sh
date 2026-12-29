#!/usr/bin/env bash
set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PATH="$HOME/.cargo/bin:$PATH"

export TIRE_SERIAL_PORT="${TIRE_SERIAL_PORT:-/dev/ttyUSB0}"
export TIRE_BIND_ADDR="${TIRE_BIND_ADDR:-0.0.0.0:8080}"
export HARDWARE_PORT="${HARDWARE_PORT:-8088}"

echo "=================================================="
echo "  SmartElex Tire & Vision Rover Controller"
echo "=================================================="
echo "Serial Port   : $TIRE_SERIAL_PORT"
echo "Web Server    : http://$TIRE_BIND_ADDR"
echo "Hardware Port : http://0.0.0.0:$HARDWARE_PORT"
echo "=================================================="

# Stop any previously running hardware service or controller
pkill -f "tire_controller" 2>/dev/null || true
pkill -f "rpi_hardware.py" 2>/dev/null || true
for pin in 10 14 15 18 22; do
    pinctrl set $pin op dl 2>/dev/null || true
done
sleep 0.5

# Start Python Zero-Lag Camera, Siren, and Ultrasonic Hardware Service
echo "[1/2] Starting Python Hardware Service (Camera RTSP + Siren + Ultrasonic)..."
python3 "$DIR/rpi_hardware.py" &
HW_PID=$!

cleanup() {
    echo ""
    echo "Stopping services..."
    kill $HW_PID 2>/dev/null || true
    pkill -f "tire_controller" 2>/dev/null || true
    pkill -f "rpi_hardware.py" 2>/dev/null || true
    for pin in 10 14 15 18 22; do
        pinctrl set $pin op dl 2>/dev/null || true
    done
    exit 0
}
trap cleanup SIGINT SIGTERM EXIT

# Give hardware service a brief moment to initialize RTSP stream and GPIO
sleep 2

IP_ADDR=$(hostname -I 2>/dev/null | awk '{print $1}')
IP_ADDR="${IP_ADDR:-10.174.197.123}"

echo "=================================================="
echo "🌐 BROWSER ACCESS URL (USE PORT 8080):"
echo "   ▶ Local (on Pi)   : http://localhost:8080"
echo "   ▶ Network (Phone) : http://${IP_ADDR}:8080"
echo "=================================================="

echo "[2/2] Starting Rust Web Controller..."
if [ -f "$DIR/target/release/tire_controller" ]; then
    "$DIR/target/release/tire_controller"
else
    echo "Release binary not found. Building with cargo..."
    cd "$DIR"
    cargo run --release
fi
