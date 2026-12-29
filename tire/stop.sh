#!/usr/bin/env bash
echo "Stopping controller and hardware services..."
pkill -f "tire_controller" 2>/dev/null || true
pkill -f "rpi_hardware.py" 2>/dev/null || true
sleep 0.5

# Explicitly force all buzzer pins to LOW (0V / silent) so it never beeps when off
for pin in 10 14 15 18 22; do
    pinctrl set $pin op dl 2>/dev/null || true
done

echo "All services stopped and buzzer pins held at 0V (silent)."

