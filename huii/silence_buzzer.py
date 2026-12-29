#!/usr/bin/env python3
"""Emergency Buzzer & Siren Silencing Script."""
import subprocess
import sys

def silence(level=0):
    try:
        subprocess.run(["pinctrl", "set", "10,14,15,18,23,24,25", "op", "dl" if level == 0 else "dh"], check=False)
        print(f"Successfully set pins [10, 14, 15, 18, 23, 24, 25] to level {level} (Silent: level 0)")
    except Exception as e:
        print(f"Error accessing GPIO: {e}")

if __name__ == "__main__":
    lvl = 0 if len(sys.argv) < 2 else int(sys.argv[1])
    silence(lvl)
