"""
PulseFind v2 — csi_processor.py
Bulletproof serial reader with auto COM port detection.
Fixes: buffer not filling, path-with-spaces, port detection.
"""

import serial
import serial.tools.list_ports
import json
import numpy as np
from collections import deque
import threading
import time
import logging

log = logging.getLogger("processor")

# Re-export shared constants so server.py can import from one place
from features import (FS, WINDOW_SEC, WINDOW_SAMPLES,
                      iq_to_amplitude, extract_features, N_FEATURES)

SERIAL_BAUD  = 921600
SMOOTH_ALPHA = 0.20    # EMA smoothing on raw amplitude


def auto_detect_port() -> str | None:
    """
    Find the ESP32 COM port automatically.
    Looks for CH340, CP210x, or FTDI chips commonly used on ESP32 boards.
    """
    KEYWORDS = ["cp210", "ch340", "ch341", "ftdi", "uart", "usb serial",
                "espressif", "esp32", "silicon labs"]
    candidates = []

    for p in serial.tools.list_ports.comports():
        desc = (p.description or "").lower()
        mfg  = (p.manufacturer or "").lower()
        hwid = (p.hwid or "").lower()
        combined = desc + mfg + hwid

        if any(k in combined for k in KEYWORDS):
            candidates.append(p.device)
            log.info(f"Candidate port: {p.device} — {p.description}")

    if not candidates:
        # Fallback: just return the first available port
        all_ports = list(serial.tools.list_ports.comports())
        if all_ports:
            log.warning(f"No ESP32 identified, trying first port: {all_ports[0].device}")
            return all_ports[0].device
        return None

    return candidates[0]


class CSIProcessor:
    """
    Thread-safe CSI pipeline.
    Call start() to begin. get_snapshot() to read latest state.
    """

    def __init__(self):
        self._buf      = deque(maxlen=WINDOW_SAMPLES)
        self._ts_buf   = deque(maxlen=WINDOW_SAMPLES)
        self._rssi_buf = deque(maxlen=100)
        self._nf_buf   = deque(maxlen=100)
        self._lock     = threading.Lock()

        # Processed outputs (updated every 5 packets)
        self._features    = np.zeros(N_FEATURES, dtype=np.float32)
        self._waveform    = []
        self._breath_sig  = []

        # Status
        self.connected    = False
        self.packet_count = 0
        self.error_count  = 0
        self.port_used    = None
        self._smooth_amp  = None

        # Calibration
        self._cal_mode    = False
        self._cal_buf     = []
        self._cal_end     = 0.0
        self._cal_cb      = None

        # RSSI baseline for depth estimation
        self.rssi_baseline = None
        self._rssi_baseline_buf = deque(maxlen=50)

    # ── Public API ─────────────────────────────────────────

    def start(self, port: str = None, baud: int = SERIAL_BAUD):
        """Start background serial reading. Auto-detects port if None."""
        t = threading.Thread(target=self._loop, args=(port, baud), daemon=True)
        t.start()

    def snapshot(self) -> dict:
        """Return a thread-safe copy of current state."""
        with self._lock:
            return {
                "amp":      np.array(self._buf, dtype=np.float64),
                "features": self._features.copy(),
                "waveform": list(self._waveform),
                "rssi":     float(np.mean(self._rssi_buf)) if self._rssi_buf else -70.0,
                "rssi_baseline": self.rssi_baseline,
                "noise_floor":   float(np.mean(self._nf_buf)) if self._nf_buf else -95.0,
            }

    def start_calibration(self, duration_sec: int = 30, done_cb=None):
        self._cal_buf  = []
        self._cal_mode = True
        self._cal_end  = time.time() + duration_sec
        self._cal_cb   = done_cb
        # Reset baseline accumulation
        self._rssi_baseline_buf.clear()
        self.rssi_baseline = None
        log.info(f"Calibration started ({duration_sec}s)")

    def status(self) -> dict:
        return {
            "connected":    self.connected,
            "packets":      self.packet_count,
            "errors":       self.error_count,
            "buffer":       len(self._buf),
            "buffer_max":   WINDOW_SAMPLES,
            "port":         self.port_used,
            "rssi":         float(np.mean(self._rssi_buf)) if self._rssi_buf else 0,
            "rssi_baseline":self.rssi_baseline,
            "cal_active":   self._cal_mode,
        }

    # ── Serial loop ────────────────────────────────────────

    def _loop(self, port, baud):
        while True:
            resolved = port or auto_detect_port()

            if not resolved:
                log.warning("No serial port found. Retrying in 5s...")
                time.sleep(5)
                continue

            self.port_used = resolved
            log.info(f"Trying port: {resolved}")

            try:
                # Use a shorter timeout so we detect disconnects faster
                ser = serial.Serial(resolved, baud,
                                    timeout=2.0,
                                    write_timeout=1.0)
                ser.reset_input_buffer()
                self.connected = True
                log.info(f"Serial open: {resolved} @ {baud}")

                while True:
                    try:
                        raw = ser.readline()
                        if not raw:
                            continue
                    except serial.SerialTimeoutException:
                        continue

                    line = raw.decode("utf-8", errors="ignore").strip()

                    # Skip heartbeat / comment lines
                    if line.startswith("[RX]") or not line:
                        continue

                    if line.startswith("{"):
                        self._handle_json(line)
                    
            except serial.SerialException as e:
                self.connected = False
                log.warning(f"Serial error on {resolved}: {e}. Retry in 3s")
                time.sleep(3)
            except Exception as e:
                self.connected = False
                self.error_count += 1
                log.error(f"Unexpected error: {e}")
                time.sleep(2)

    def _handle_json(self, line: str):
        try:
            d    = json.loads(line)
            raw  = d.get("d") or d.get("csi")
            if not raw:
                return

            rssi = float(d.get("r", d.get("rssi", -70)))
            nf   = float(d.get("nf", -95))
            ts   = int(d.get("t", d.get("ts", time.time() * 1000)))

            amp = iq_to_amplitude(raw)
            if amp == 0.0:
                return

            self.packet_count += 1

            # EMA smoothing
            if self._smooth_amp is None:
                self._smooth_amp = amp
            else:
                self._smooth_amp = (SMOOTH_ALPHA * amp +
                                    (1 - SMOOTH_ALPHA) * self._smooth_amp)

            # Calibration
            if self._cal_mode:
                self._cal_buf.append(self._smooth_amp)
                self._rssi_baseline_buf.append(rssi)
                if time.time() >= self._cal_end:
                    self._cal_mode = False
                    arr = np.array(self._cal_buf)
                    self.rssi_baseline = float(np.mean(self._rssi_baseline_buf))
                    log.info(f"Cal done: {len(arr)} samples, "
                             f"rssi_baseline={self.rssi_baseline:.1f}")
                    if self._cal_cb:
                        self._cal_cb(arr)

            with self._lock:
                self._buf.append(self._smooth_amp)
                self._ts_buf.append(ts)
                self._rssi_buf.append(rssi)
                self._nf_buf.append(nf)

            # Recompute features every 5 packets
            if self.packet_count % 5 == 0:
                self._recompute()

        except (json.JSONDecodeError, KeyError, ValueError):
            pass
        except Exception as e:
            log.debug(f"parse error: {e}")

    def _recompute(self):
        with self._lock:
            arr = np.array(self._buf, dtype=np.float64)

        if len(arr) < FS * 5:
            return

        feat, bsig = extract_features(arr, FS)

        # Waveform: last 5 seconds, normalised
        disp = bsig[-FS * 5:]
        s    = np.std(disp)
        if s > 1e-8:
            disp = (disp - np.mean(disp)) / s

        with self._lock:
            self._features   = feat
            self._waveform   = [round(float(v), 4) for v in disp]
            self._breath_sig = [round(float(v), 4) for v in bsig[-50:]]
