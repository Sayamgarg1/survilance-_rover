import time
import threading
import logging
from typing import Dict, Any, List

from config import (
    SIREN_PIN_1, SIREN_PIN_2, SIREN_PIN_3,
    SIREN_ACTIVE_HIGH, SIREN_TEST_DURATION
)

logger = logging.getLogger("GPIOController")

class SirenController:
    """
    Direct Hardware GPIO Controller for Raspberry Pi 4B Siren Relay.
    Drives Pins 10, 14 (and 15) using native low-level lgpio with gpiozero fallback.
    Supports both Active-HIGH and Active-LOW relay boards.
    """
    def __init__(
        self,
        pins: List[int] = [SIREN_PIN_1, SIREN_PIN_2, SIREN_PIN_3],
        active_high: bool = SIREN_ACTIVE_HIGH
    ):
        self.pins = pins
        self.active_high = active_high
        self.lock = threading.Lock()

        self.status = "STANDBY"  # "STANDBY", "ACTIVE", "MUTED", "TESTING"
        self.pin_states = {p: False for p in self.pins}
        self.last_triggered_time = None
        self.trigger_reason = None
        self.is_hardware_available = False
        self.driver_name = "Simulation Safe Mode"
        self.test_thread = None

        # lgpio handle
        self.lgpio_handle = None
        self.gpiozero_devs = []

        self._init_hardware()
        self._apply_hardware_pins()

    def _init_hardware(self):
        """Initialize low-level GPIO chip via lgpio or gpiozero."""
        # Method 1: Try direct native lgpio
        try:
            import lgpio
            self.lgpio_handle = lgpio.gpiochip_open(0)
            for p in self.pins:
                # Default to inactive level
                inactive_level = 0 if self.active_high else 1
                lgpio.gpio_claim_output(self.lgpio_handle, p, inactive_level)
            self.is_hardware_available = True
            self.driver_name = "Raspberry Pi lgpio (Hardware Direct)"
            logger.info(f"Initialized physical GPIO siren via lgpio on pins: {self.pins}")
            return
        except Exception as e:
            logger.debug(f"lgpio init failed ({e}), trying gpiozero...")

        # Method 2: Try gpiozero
        try:
            from gpiozero import OutputDevice
            self.gpiozero_devs = []
            for p in self.pins:
                dev = OutputDevice(p, active_high=self.active_high, initial_value=False)
                self.gpiozero_devs.append(dev)
            self.is_hardware_available = True
            self.driver_name = "Raspberry Pi gpiozero (Hardware)"
            logger.info(f"Initialized physical GPIO siren via gpiozero on pins: {self.pins}")
            return
        except Exception as e:
            logger.warning(f"Hardware GPIO unavailable ({e}). Running in simulation mode.")
            self.is_hardware_available = False
            self.driver_name = "Simulation Safe Mode"

    def _apply_hardware_pins(self):
        """Write current logical pin_states to physical hardware."""
        active_now = (self.status in ("ACTIVE", "TESTING"))
        
        # Determine actual electrical level (HIGH = 1, LOW = 0)
        # If Active-HIGH: active -> 1, standby -> 0
        # If Active-LOW:  active -> 0, standby -> 1
        level = 1 if (active_now == self.active_high) else 0

        for p in self.pins:
            self.pin_states[p] = (level == 1)

        if self.is_hardware_available:
            # lgpio path
            if self.lgpio_handle is not None:
                try:
                    import lgpio
                    for p in self.pins:
                        lgpio.gpio_write(self.lgpio_handle, p, level)
                except Exception as e:
                    logger.error(f"lgpio write error: {e}")

            # gpiozero path
            elif self.gpiozero_devs:
                try:
                    for dev in self.gpiozero_devs:
                        if active_now:
                            dev.on()
                        else:
                            dev.off()
                except Exception as e:
                    logger.error(f"gpiozero write error: {e}")

    def activate_siren(self, reason: str = "Fire Confirmed on Camera") -> Dict[str, Any]:
        """Energize the siren relay on pins 10 & 14."""
        with self.lock:
            if self.status == "MUTED":
                return self.get_status()

            self.status = "ACTIVE"
            self.last_triggered_time = time.time()
            self.trigger_reason = reason
            self._apply_hardware_pins()

            logger.warning(f"🚨 SIREN ACTIVATED on Pins {self.pins}! Active-High={self.active_high}. Reason: {reason}")
            return self.get_status()

    def mute_siren(self) -> Dict[str, Any]:
        """Silence the siren buzzer without clearing the alert history."""
        with self.lock:
            self.status = "MUTED"
            self._apply_hardware_pins()
            logger.info("🔕 Siren muted from web interface.")
            return self.get_status()

    def reset_siren(self) -> Dict[str, Any]:
        """Reset the siren to normal standby state."""
        with self.lock:
            self.status = "STANDBY"
            self.trigger_reason = None
            self._apply_hardware_pins()
            logger.info("✅ Siren reset to STANDBY.")
            return self.get_status()

    def test_siren(self, duration: float = SIREN_TEST_DURATION) -> Dict[str, Any]:
        """Pulse the siren for testing physical buzzer and relay wiring."""
        with self.lock:
            old_status = self.status
            self.status = "TESTING"
            self.trigger_reason = "Manual Hardware Test Pulse"
            self._apply_hardware_pins()

            def _stop_test():
                time.sleep(duration)
                with self.lock:
                    self.status = "STANDBY" if old_status != "ACTIVE" else old_status
                    self._apply_hardware_pins()
                    logger.info("Siren hardware test pulse completed.")

            self.test_thread = threading.Thread(target=_stop_test, daemon=True)
            self.test_thread.start()
            return self.get_status()

    def set_polarity(self, active_high: bool) -> Dict[str, Any]:
        """Toggle relay active polarity (Active-HIGH vs Active-LOW)."""
        with self.lock:
            self.active_high = active_high
            self._apply_hardware_pins()
            logger.info(f"Relay polarity switched to: {'Active-HIGH (3.3V on)' if self.active_high else 'Active-LOW (0V on)'}")
            return self.get_status()

    def get_status(self) -> Dict[str, Any]:
        """Return the current siren status, electrical levels, and hardware mode."""
        is_active = (self.status in ("ACTIVE", "TESTING"))
        return {
            "status": self.status,
            "is_active": is_active,
            "active_high": self.active_high,
            "polarity_label": "Active HIGH (3.3V on trigger)" if self.active_high else "Active LOW (0V on trigger)",
            "pins": self.pins,
            "pin_states": self.pin_states,
            "pin_10_level": "HIGH (3.3V)" if self.pin_states.get(10) else "LOW (0V)",
            "pin_14_level": "HIGH (3.3V)" if self.pin_states.get(14) else "LOW (0V)",
            "pin_15_level": "HIGH (3.3V)" if self.pin_states.get(15) else "LOW (0V)",
            "hardware_mode": self.driver_name,
            "last_triggered_time": self.last_triggered_time,
            "trigger_reason": self.trigger_reason
        }

    def cleanup(self):
        """Release GPIO pins cleanly on shutdown."""
        try:
            if self.lgpio_handle is not None:
                import lgpio
                for p in self.pins:
                    lgpio.gpio_write(self.lgpio_handle, p, 0)
                lgpio.gpiochip_close(self.lgpio_handle)
        except Exception:
            pass


# Global singleton instance
siren_controller = SirenController()
