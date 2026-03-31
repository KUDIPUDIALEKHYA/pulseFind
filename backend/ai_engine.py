"""
PulseFind v2 — ai_engine.py
Model inference + heuristic fallback + depth estimation.
Never crashes — always returns a valid result dict.
"""

import numpy as np
import joblib, os, logging, time
from collections import deque
from features import N_FEATURES, estimate_depth

log = logging.getLogger("ai_engine")

MODELS_DIR = os.path.join(os.path.dirname(__file__), '..', 'models')

# Smoothing parameters
BPM_ALPHA  = 0.12   # low = smoother BPM on screen
CONF_ALPHA = 0.18
ANOM_ALPHA = 0.08


class AIEngine:

    def __init__(self):
        self._m    = {}
        self._mode = "heuristic"
        self._bpm_hist   = deque(maxlen=30)
        self._bpm_smooth = 16.0
        self._conf_smooth= 0.0
        self._anom_smooth= 0.0
        self._load()

    # ── Loading ───────────────────────────────────────────

    def _load(self):
        FILES = {
            "presence": "presence.pkl",
            "bpm":      "bpm.pkl",
            "counter":  "counter.pkl",
            "anomaly":  "anomaly.pkl",
            "noise":    "noise.pkl",
            "noise_meta":"noise_meta.pkl",
        }
        ok = 0
        for key, fname in FILES.items():
            path = os.path.join(MODELS_DIR, fname)
            if os.path.exists(path):
                try:
                    self._m[key] = joblib.load(path)
                    ok += 1
                except Exception as e:
                    log.warning(f"Cannot load {fname}: {e}")
        self._mode = "model" if ok >= 3 else "heuristic"
        log.info(f"AI mode: {self._mode} ({ok}/{len(FILES)} models)")

    def reload(self):
        self._m = {}
        self._load()

    # ── Main inference ────────────────────────────────────

    def analyze(self, features: np.ndarray,
                rssi: float = -70.0,
                rssi_baseline: float = None,
                noise_floor: float = -95.0) -> dict:
        """
        features      : 20-element vector from extract_features()
        rssi          : current RSSI reading
        rssi_baseline : RSSI during calibration (no survivor)
        noise_floor   : ESP32 noise floor reading
        """
        f = np.array(features, dtype=np.float32).reshape(1, -1)

        # ── Inference ─────────────────────────────────────
        if self._mode == "model":
            r = self._model(f)
        else:
            r = self._heuristic(features)

        # ── Smoothing ─────────────────────────────────────
        r = self._smooth(r)

        # ── Depth estimation ──────────────────────────────
        if rssi_baseline is not None and r["presence"]:
            depth = estimate_depth(rssi, rssi_baseline, noise_floor)
        else:
            # No calibration yet — use RSSI alone for rough estimate
            depth = estimate_depth(rssi, rssi - 5, noise_floor)
            depth["confidence"] = min(depth["confidence"], 0.3)

        r["depth"]  = depth
        r["rssi"]   = round(rssi, 1)

        # ── Priority ──────────────────────────────────────
        r["priority"], r["survival_window"] = \
            self._priority(r["presence"], r["bpm_smoothed"], r["confidence"])

        r["mode"] = self._mode
        r["ts"]   = time.time()
        return r

    # ── Model path ────────────────────────────────────────

    def _model(self, f):
        r = dict(presence=False, confidence=0.0, bpm=0.0,
                 people_count=0, noise_class="unknown",
                 anomaly_score=0.0, anomaly_flag=False)

        # Presence
        if "presence" in self._m:
            try:
                pred   = int(self._m["presence"].predict(f)[0])
                proba  = self._m["presence"].predict_proba(f)[0]
                r["presence"]   = bool(pred)
                r["confidence"] = float(proba[1])
            except Exception:
                r.update(self._heuristic_presence(f[0]))

        # BPM
        if r["presence"] and "bpm" in self._m:
            try:
                bpm = float(self._m["bpm"].predict(f)[0])
                r["bpm"] = float(np.clip(bpm, 4, 60))
            except Exception:
                r["bpm"] = self._heuristic_bpm(f[0])

        # People count
        if "counter" in self._m:
            try:
                r["people_count"] = int(
                    self._m["counter"].predict(f)[0])
            except Exception:
                r["people_count"] = 1 if r["presence"] else 0

        # Noise class
        if "noise" in self._m:
            try:
                idx     = int(self._m["noise"].predict(f)[0])
                classes = self._m.get("noise_meta", {}).get(
                    "classes", [])
                r["noise_class"] = (classes[idx]
                                    if idx < len(classes) else str(idx))
            except Exception:
                pass

        # Anomaly
        if "anomaly" in self._m:
            try:
                m    = self._m["anomaly"]
                f_sc = m.named_steps["sc"].transform(f)
                score= float(m.named_steps["iso"].decision_function(f_sc)[0])
                danger = float(np.clip((-score + 0.05) * 6, 0, 1))
                r["anomaly_score"] = danger
                r["anomaly_flag"]  = danger > 0.65
            except Exception:
                pass

        return r

    # ── Heuristic path ────────────────────────────────────

    def _heuristic(self, feat):
        bio  = float(feat[0])
        df   = float(feat[3])
        hf   = float(feat[17])
        pres = bio > 0.18
        conf = float(np.clip((bio - 0.05) / 0.5, 0, 1))
        bpm  = float(np.clip(df * 60, 4, 60)) if pres and df > 0 else 0.0
        return dict(
            presence=pres, confidence=conf,
            bpm=bpm, people_count=1 if pres else 0,
            noise_class="unknown",
            anomaly_score=float(np.clip(hf * 5, 0, 1)),
            anomaly_flag=hf * 5 > 0.65
        )

    def _heuristic_presence(self, feat):
        bio  = float(feat[0])
        pres = bio > 0.18
        conf = float(np.clip((bio - 0.05) / 0.5, 0, 1))
        return {"presence": pres, "confidence": conf}

    def _heuristic_bpm(self, feat):
        df = float(feat[3])
        return float(np.clip(df * 60, 4, 60)) if df > 0 else 16.0

    # ── Smoothing ─────────────────────────────────────────

    def _smooth(self, r):
        bpm  = r.get("bpm", 0.0)
        conf = r.get("confidence", 0.0)
        anom = r.get("anomaly_score", 0.0)

        if r.get("presence") and bpm > 0:
            self._bpm_hist.append(bpm)
            self._bpm_smooth = (BPM_ALPHA * bpm +
                                (1 - BPM_ALPHA) * self._bpm_smooth)
        elif not r.get("presence"):
            self._bpm_smooth *= 0.97

        self._conf_smooth = CONF_ALPHA*conf + (1-CONF_ALPHA)*self._conf_smooth
        self._anom_smooth = ANOM_ALPHA*anom + (1-ANOM_ALPHA)*self._anom_smooth

        med = (float(np.median(list(self._bpm_hist)[-10:]))
               if len(self._bpm_hist) >= 5 else self._bpm_smooth)

        r["bpm_smoothed"]  = round(med, 1)
        r["confidence"]    = round(self._conf_smooth, 3)
        r["anomaly_score"] = round(self._anom_smooth, 3)
        r["anomaly_flag"]  = self._anom_smooth > 0.65
        return r

    # ── Priority ──────────────────────────────────────────

    @staticmethod
    def _priority(presence, bpm, conf):
        if not presence or bpm < 1:
            return "CLEAR", "—"
        if bpm < 8 or bpm > 30:
            return "CRITICAL", "< 40 min"
        if bpm < 10 or bpm > 25 or conf < 0.35:
            return "SERIOUS", "1–3 hrs"
        return "STABLE", "3–6 hrs"


# ── Quick test ────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
    from features import extract_features, FS
    import numpy as np

    engine = AIEngine()
    print(f"\nMode: {engine._mode}\n")

    t   = np.linspace(0, 15, 15*FS)
    sig = 0.8*np.sin(2*np.pi*(16/60)*t) + 0.07*np.random.randn(len(t))
    feat, _ = extract_features(sig, FS)
    r = engine.analyze(feat, rssi=-55, rssi_baseline=-48)

    for k, v in r.items():
        print(f"  {k:18s}: {v}")
