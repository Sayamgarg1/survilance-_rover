#!/usr/bin/env python3
"""GPIO Siren & Buzzer Guardian Daemon.
Continuously holds GPIO pins 10, 14, 15 at HIGH (level 1) to keep active-low relays completely silent.
"""
import time
import sys

def run_daemon(level=1):
    try:
        import lgpio
        h = lgpio.gpiochip_open(0)
        pins = [10, 14, 15]
        for p in pins:
            lgpio.gpio_claim_output(h, p, level)
            lgpio.gpio_write(h, p, level)
        print(f"GPIO Guardian holding pins {pins} at level {level} permanently.")
        sys.stdout.flush()
        while True:
            for p in pins:
                lgpio.gpio_write(h, p, level)
            time.sleep(1.0)
    except Exception as e:
        print(f"GPIO Error: {e}")
        time.sleep(1.0)

if __name__ == "__main__":
    lvl = 1 if len(sys.argv) < 2 else int(sys.argv[1])
    run_daemon(lvl)
