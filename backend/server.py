"""
PulseFind v2 — server.py

Run:
  python run.py              ← recommended (auto-detects port)
  uvicorn server:app --port 8000          ← demo mode
  PULSEFIND_PORT=COM3 uvicorn server:app --port 8000
"""

import os, sys, asyncio, json, time, threading, logging
import numpy as np
from contextlib import asynccontextmanager
from collections import deque

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from csi_processor import CSIProcessor, WINDOW_SAMPLES, FS
from ai_engine     import AIEngine
from features      import extract_features

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s [%(name)s] %(message)s")
log = logging.getLogger("server")

PORT      = os.environ.get("PULSEFIND_PORT", "").strip()
DEMO_MODE = PORT == ""

# ── Global objects ────────────────────────────────────────
proc   = CSIProcessor()
engine = AIEngine()
clients: set[WebSocket] = set()

# Calibration state
_cal_lock     = threading.Lock()
_cal_active   = False
_cal_start    = 0.0
_cal_duration = 30

# Latest broadcast payload
latest: dict = {
    "presence": False, "confidence": 0, "bpm": 0,
    "bpm_smoothed": 0, "people_count": 0,
    "noise_class": "scanning", "anomaly_score": 0,
    "anomaly_flag": False, "priority": "CLEAR",
    "survival_window": "—", "waveform": [],
    "depth": {"depth_m": 0, "distance_m": 0,
              "confidence": 0, "signal_pct": 0, "rssi_delta": 0},
    "rssi": -70, "mode": "booting", "demo_mode": DEMO_MODE,
    "connected": False, "buffer_fill": 0,
    "buffer_max": WINDOW_SAMPLES, "ts": 0,
    "cal_active": False, "cal_progress": 0,
}


# ── Demo generator ────────────────────────────────────────
class DemoGen:
    """Realistic synthetic data when no ESP32 is connected."""
    def __init__(self):
        self._buf  = deque(maxlen=WINDOW_SAMPLES)
        self._t    = 0.0
        self._bpm  = 16.0
        self._rssi = -52.0
        self._run  = False

    def start(self):
        self._run = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        dt = 1.0 / FS
        while self._run:
            self._bpm  = float(np.clip(
                self._bpm + np.random.uniform(-0.04, 0.04), 12, 22))
            self._rssi = float(np.clip(
                self._rssi + np.random.uniform(-0.2, 0.2), -65, -40))
            f   = self._bpm / 60.0
            amp = (0.8 * np.sin(2*np.pi*f*self._t)
                   + 0.12 * np.sin(2*np.pi*2*f*self._t)
                   + 0.06 * np.random.randn())
            self._buf.append(amp)
            self._t += dt
            time.sleep(dt)

    def get(self):
        return (np.array(self._buf, dtype=np.float64),
                self._rssi)

demo = DemoGen()


# ── Analysis loop ─────────────────────────────────────────
async def analysis_loop():
    global latest
    while True:
        await asyncio.sleep(0.25)

        try:
            if DEMO_MODE:
                amp, rssi = demo.get()
                connected = True
                rssi_base = rssi - 7.0   # Simulate 7dB wall loss
                nf        = -95.0
            else:
                snap      = proc.snapshot()
                amp       = snap["amp"]
                rssi      = snap["rssi"]
                rssi_base = snap["rssi_baseline"]
                nf        = snap["noise_floor"]
                connected = proc.connected

            buf_fill = len(amp)

            if buf_fill < FS * 5:
                latest.update({
                    "connected": connected,
                    "buffer_fill": buf_fill,
                    "ts": time.time(),
                    "mode": "warming_up",
                    "demo_mode": DEMO_MODE,
                })
                await _broadcast()
                continue

            feat, bsig = extract_features(amp, FS)

            result = engine.analyze(
                feat, rssi=rssi,
                rssi_baseline=rssi_base,
                noise_floor=nf
            )

            # Waveform
            wf  = bsig[-100:]
            s   = np.std(wf)
            if s > 1e-8:
                wf = (wf - np.mean(wf)) / s
            waveform = [round(float(v), 3) for v in wf]

            # Calibration progress
            with _cal_lock:
                is_cal    = _cal_active
                cal_prog  = (min((time.time()-_cal_start)/_cal_duration, 1.0)
                             if _cal_active else 0.0)

            latest = {
                **result,
                "waveform":     waveform,
                "connected":    connected,
                "demo_mode":    DEMO_MODE,
                "buffer_fill":  buf_fill,
                "buffer_max":   WINDOW_SAMPLES,
                "ts":           time.time(),
                "cal_active":   is_cal,
                "cal_progress": round(cal_prog, 2),
                "port":         proc.port_used or "DEMO",
                "packets":      proc.packet_count,
            }
            await _broadcast()

        except Exception as e:
            log.debug(f"Analysis error: {e}")


async def _broadcast():
    if not clients:
        return
    msg  = json.dumps(latest, default=str)
    dead = set()
    for ws in clients:
        try:
            await ws.send_text(msg)
        except Exception:
            dead.add(ws)
    clients.difference_update(dead)


# ── Calibration helpers ───────────────────────────────────

def _retrain(arr: np.ndarray):
    """Re-train presence + BPM models with real calibration data."""
    try:
        import subprocess
        data_path = os.path.join(HERE, '..', 'models', '_cal.npy')
        np.save(data_path, arr)
        res = subprocess.run(
            [sys.executable,
             os.path.join(HERE, '..', 'models', 'train_models.py'),
             '--quick', '--real', data_path],
            capture_output=True, text=True, timeout=120
        )
        if res.returncode == 0:
            engine.reload()
            log.info("Models reloaded after calibration.")
        else:
            log.warning(f"Retrain failed: {res.stderr[-200:]}")
    except Exception as e:
        log.error(f"Retrain error: {e}")
    finally:
        global _cal_active
        with _cal_lock:
            _cal_active = False


# ── Lifespan ──────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    if DEMO_MODE:
        log.info("DEMO MODE — no serial port")
        demo.start()
    else:
        log.info(f"Starting serial reader on port: {PORT or 'AUTO'}")
        proc.start(PORT or None)

    task = asyncio.create_task(analysis_loop())
    yield
    task.cancel()


app = FastAPI(title="PulseFind v2", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"],
                   allow_methods=["*"], allow_headers=["*"])


# ── Routes ────────────────────────────────────────────────
@app.get("/status")
def status():
    return {
        "demo_mode":   DEMO_MODE,
        "connected":   latest.get("connected"),
        "buffer_fill": latest.get("buffer_fill"),
        "buffer_max":  WINDOW_SAMPLES,
        "port":        PORT or "AUTO",
        "model_mode":  engine._mode,
        "packets":     proc.packet_count,
        "errors":      proc.error_count,
    }

@app.get("/latest")
def get_latest():
    return latest

@app.post("/calibrate/start")
def cal_start():
    global _cal_active, _cal_start
    with _cal_lock:
        _cal_active = True
        _cal_start  = time.time()

    def _done(arr):
        threading.Thread(target=_retrain, args=(arr,), daemon=True).start()

    if not DEMO_MODE:
        proc.start_calibration(_cal_duration, done_cb=_done)
    else:
        def _fake():
            time.sleep(_cal_duration)
            global _cal_active
            with _cal_lock:
                _cal_active = False
        threading.Thread(target=_fake, daemon=True).start()

    return {"status": "started", "duration": _cal_duration}

@app.post("/calibrate/stop")
def cal_stop():
    global _cal_active
    with _cal_lock:
        _cal_active = False
    if not DEMO_MODE:
        proc._cal_mode = False
    return {"status": "stopped"}

@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    clients.add(ws)
    log.info(f"Client connected ({len(clients)} total)")
    try:
        await ws.send_text(json.dumps(latest, default=str))
        while True:
            try:
                await asyncio.wait_for(ws.receive_text(), timeout=30)
            except asyncio.TimeoutError:
                pass
    except WebSocketDisconnect:
        pass
    finally:
        clients.discard(ws)
        log.info(f"Client disconnected ({len(clients)} total)")
