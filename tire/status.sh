#!/usr/bin/env bash
echo "=========================================="
echo "  SmartElex Controller & Hardware Status"
echo "=========================================="

echo "[Process Status]"
ps aux | grep -E "tire_controller|rpi_hardware\.py" | grep -v grep || echo "No rover services running."

echo ""
echo "[Web Server Check (Port 8080)]"
curl -s -o /dev/null -w "HTTP Status: %{http_code}\n" http://127.0.0.1:8080/ 2>/dev/null || echo "Web server port 8080 is unreachable."

echo ""
echo "[Hardware Telemetry Check]"
curl -s http://127.0.0.1:8080/api/hardware/status 2>/dev/null || echo "Hardware API offline."
echo ""
