#!/usr/bin/env bash
set -e

PORT="${1:-/dev/ttyUSB0}"
BAUD="115200"
SKETCH_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/arduino"
SKETCH="$SKETCH_DIR/arduino_motor_controller.ino"
BUILD_DIR="/tmp/arduino-build"

echo "=== Flashing SmartElex Arduino Uno Motor Controller ==="
echo "Port: $PORT"
echo "Sketch: $SKETCH"

mkdir -p "$BUILD_DIR"
arduino-builder -compile -hardware /usr/share/arduino/hardware -tools /usr/bin -fqbn arduino:avr:uno -build-path "$BUILD_DIR" "$SKETCH"

HEX_FILE="$BUILD_DIR/arduino_motor_controller.ino.hex"
cp "$HEX_FILE" "$SKETCH_DIR/"

echo "Uploading HEX to $PORT..."
avrdude -C /etc/avrdude.conf -p atmega328p -c arduino -P "$PORT" -b "$BAUD" -D -U flash:w:"$HEX_FILE":i

echo "=== Flashing completed successfully! ==="
