#!/usr/bin/env bash
set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PATH="$HOME/.cargo/bin:$PATH"

export TIRE_SERIAL_PORT="${TIRE_SERIAL_PORT:-/dev/ttyUSB0}"
export TIRE_BIND_ADDR="${TIRE_BIND_ADDR:-0.0.0.0:8080}"
export HARDWARE_PORT="${HARDWARE_PORT:-8088}"

echo "=================================================="
echo "  Starting SmartElex Rover Background Daemon"
echo "=================================================="

# Stop any existing instances cleanly
pkill -f "tire_controller" 2>/dev/null || true
pkill -f "rpi_hardware.py" 2>/dev/null || true
for pin in 10 14 15 18 22; do
    pinctrl set $pin op dl 2>/dev/null || true
done
sleep 1

# 1. Start Python Hardware Service (Camera RTSP + Siren + Ultrasonic)
echo "[1/2] Launching Python Hardware Service (Port $HARDWARE_PORT)..."
nohup python3 "$DIR/rpi_hardware.py" > "$DIR/rpi_hardware.log" 2>&1 &
HW_PID=$!
echo "Hardware Service PID: $HW_PID"

# Give camera RTSP connection 2.5 seconds to establish
sleep 2.5

# 2. Start Rust Web Controller (Port 8080)
echo "[2/2] Launching Rust Web Controller (Port 8080)..."
if [ ! -f "$DIR/target/release/tire_controller" ]; then
    echo "Compiling release binary..."
    cargo build --release --manifest-path "$DIR/Cargo.toml"
fi

nohup "$DIR/target/release/tire_controller" > "$DIR/tire_controller.log" 2>&1 &
CTRL_PID=$!
echo "Rust Controller PID: $CTRL_PID"

disown -a 2>/dev/null || true
sleep 1

# Verify both are running
echo "=================================================="
if kill -0 $CTRL_PID 2>/dev/null && kill -0 $HW_PID 2>/dev/null; then
    echo "✅ Rover Services successfully started in background!"
    echo "   Web Dashboard : http://localhost:8080"
    echo "   LAN Access    : http://10.174.197.123:8080"
    echo "   Hardware Port : http://localhost:8088"
    echo "   Logs: $DIR/tire_controller.log and $DIR/rpi_hardware.log"
else
    echo "❌ Error: One or more services failed to start. Check logs:"
    cat "$DIR/tire_controller.log" 2>/dev/null || true
    cat "$DIR/rpi_hardware.log" 2>/dev/null || true
    exit 1
fi
echo "=================================================="
