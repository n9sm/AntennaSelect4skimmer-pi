#!/usr/bin/env python3
"""Skimmer Pi GPIO antenna selector. GPIO numbering is BCM."""
#29/12/2026 ver. 1 
import json
import signal
import sys
import time
from urllib.request import urlopen
from urllib.error import URLError, HTTPError

try:
    import RPi.GPIO as GPIO
except ImportError:
    print("ERROR: RPi.GPIO-compatible module not found (rpi-lgpio is suitable on Raspberry Pi OS).")
    sys.exit(1)

# --------------------------- USER CONFIGURATION ---------------------------
STATUS_URL = "http://127.0.0.1:8080/api/status"
POLL_INTERVAL_SEC = 0.5
HTTP_TIMEOUT_SEC = 2.0

# BCM GPIOs. Enable/disable spare relays here.
RELAYS = {
    "Ant1": {"gpio": 17, "enabled": True},
    "Ant2": {"gpio": 27, "enabled": True},
    "Ant3": {"gpio": 22, "enabled": False}, #disabled for now
    "Ant4": {"gpio": 23, "enabled": False}, #disabled for now
    "Ant5": {"gpio": 24, "enabled": False}, #disabled for now
}
RELAY_ACTIVE_LOW = True       # Set False for active-high relay boards.
SWITCH_GAP_SEC = 0.20         # All relays OFF before the new one turns ON.
DEBUG_STATUS = False          # True prints every API poll.

# Initial mapping: every band selects Ant1. Change individual entries.
BAND_TO_ANTENNA = {
    "160m": "Ant1",
    "80m":  "Ant1",
    "60m":  "Ant1",
    "40m":  "Ant1",
    "30m":  "Ant1",
    "20m":  "Ant2",
    "17m":  "Ant1",
    "15m":  "Ant2",
    "12m":  "Ant1",
    "10m":  "Ant2",
    "6m":   "Ant1",
}

BAND_LIMITS_HZ = (
    ("160m", 1_800_000, 2_000_000),
    ("80m",  3_500_000, 4_000_000),
    ("60m",  5_250_000, 5_450_000),
    ("40m",  7_000_000, 7_300_000),
    ("30m", 10_100_000, 10_150_000),
    ("20m", 14_000_000, 14_350_000),
    ("17m", 18_068_000, 18_168_000),
    ("15m", 21_000_000, 21_450_000),
    ("12m", 24_890_000, 24_990_000),
    ("10m", 28_000_000, 29_700_000),
    ("6m",  50_000_000, 54_000_000),
)
# -------------------------------------------------------------------------

def band_from_frequency(freq_hz):
    try:
        f = float(freq_hz)
    except (TypeError, ValueError):
        return None
    for band, low, high in BAND_LIMITS_HZ:
        if low <= f <= high:
            return band
    return None

def inactive_level():
    return GPIO.HIGH if RELAY_ACTIVE_LOW else GPIO.LOW

def active_level():
    return GPIO.LOW if RELAY_ACTIVE_LOW else GPIO.HIGH

class Controller:
    def __init__(self):
        self.current = None
        self.running = True
        GPIO.setwarnings(False)
        GPIO.setmode(GPIO.BCM)
        for cfg in RELAYS.values():
            if cfg["enabled"]:
                GPIO.setup(cfg["gpio"], GPIO.OUT, initial=inactive_level())
        enabled = [f'{n}=BCM{c["gpio"]}' for n, c in RELAYS.items() if c["enabled"]]
        if not enabled:
            raise RuntimeError("No relay is enabled in RELAYS")
        print("Skimmer Pi antenna controller started")
        print("Enabled: " + ", ".join(enabled))
        print(f"API: {STATUS_URL}; relay logic: {'active-low' if RELAY_ACTIVE_LOW else 'active-high'}")

    def select(self, antenna, band, frequency_hz):
        if antenna not in RELAYS:
            print(f"WARNING: {band} maps to unknown relay {antenna!r}; keeping current antenna")
            return
        cfg = RELAYS[antenna]
        if not cfg["enabled"]:
            print(f"WARNING: {antenna} is disabled but selected for {band}; keeping current antenna")
            return
        if antenna == self.current:
            return

        # Break-before-make: release all enabled coils, wait, then select one.
        for item in RELAYS.values():
            if item["enabled"]:
                GPIO.output(item["gpio"], inactive_level())
        time.sleep(SWITCH_GAP_SEC)
        GPIO.output(cfg["gpio"], active_level())
        self.current = antenna

        # Temporary diagnostic: one line only on actual commutation.
        print(f"{antenna} | {band} | {float(frequency_hz)/1e6:.5f} MHz", flush=True)

    def shutdown(self):
        for cfg in RELAYS.values():
            if cfg["enabled"]:
                GPIO.output(cfg["gpio"], inactive_level())
        GPIO.cleanup()
        print("\nStopped; relay coils de-energized.")

def read_status():
    with urlopen(STATUS_URL, timeout=HTTP_TIMEOUT_SEC) as response:
        return json.loads(response.read().decode("utf-8"))

def main():
    ctl = Controller()
    def stop(_sig, _frame):
        ctl.running = False
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    last_error = None
    try:
        while ctl.running:
            started = time.monotonic()
            try:
                status = read_status()
                freq = status.get("frequency_hz")
                band = band_from_frequency(freq)
                if DEBUG_STATUS:
                    print(f"DEBUG: frequency_hz={freq}, band={band}, hopping={status.get('hopping')}")
                if band is None:
                    msg = f"unknown frequency {freq!r} Hz"
                    if msg != last_error:
                        print(f"WARNING: {msg}; retaining current antenna")
                    last_error = msg
                else:
                    antenna = BAND_TO_ANTENNA.get(band)
                    if antenna is None:
                        msg = f"no antenna mapping for {band}"
                        if msg != last_error:
                            print(f"WARNING: {msg}; retaining current antenna")
                        last_error = msg
                    else:
                        ctl.select(antenna, band, freq)
                        last_error = None
            except (URLError, HTTPError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
                msg = f"{type(exc).__name__}: {exc}"
                if msg != last_error:
                    print(f"WARNING: Skimmer Pi API unavailable ({msg}); retaining current antenna")
                last_error = msg
            time.sleep(max(0.0, POLL_INTERVAL_SEC - (time.monotonic() - started)))
    finally:
        ctl.shutdown()

if __name__ == "__main__":
    main()
