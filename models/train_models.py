"""
PulseFind v2 — train_models.py

Usage:
  python train_models.py          # full training ~3 min
  python train_models --quick     # fast demo training ~45s
  python train_models --real X.npy [--bpms Y.npy]
"""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'backend'))

import numpy as np
from scipy import signal as sp
from sklearn.ensemble import (GradientBoostingClassifier,
                               GradientBoostingRegressor,
                               RandomForestClassifier,
                               IsolationForest)
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline
from sklearn.model_selection import cross_val_score, StratifiedKFold
import joblib, argparse, time

from features import extract_features, FS, N_FEATURES

MODELS_DIR = os.path.dirname(os.path.abspath(__file__))
os.makedirs(MODELS_DIR, exist_ok=True)
np.random.seed(42)
DUR = 30   # seconds per synthetic sample


# ── Signal generators ─────────────────────────────────────

def synth_breath(bpm, fs=FS, dur=DUR, amp=1.0, noise=0.08):
    t   = np.linspace(0, dur, int(dur * fs))
    f   = bpm / 60.0
    s   = amp * np.sin(2*np.pi*f*t)
    s  += 0.18 * amp * np.sin(2*np.pi*2*f*t + 0.4)
    jit = 0.12 * np.cumsum(np.random.randn(len(t))) / fs
    s  += 0.25 * amp * np.sin(2*np.pi*f*t + jit)
    s  *= 1.0 + 0.15 * np.sin(2*np.pi*0.05*t)
    s  += noise * np.random.randn(len(t))
    s  += 0.05 * np.sin(2*np.pi*0.008*t)
    return s

def synth_noise(kind, fs=FS, dur=DUR):
    t = np.linspace(0, dur, int(dur * fs))
    s = np.zeros(len(t))
    if kind == "empty":
        s = 0.03 * np.random.randn(len(t))
    elif kind == "machinery":
        for f in np.random.uniform(5, 30, 3):
            s += np.random.uniform(0.1, 0.6) * np.sin(2*np.pi*f*t)
        s += 0.1 * np.random.randn(len(t))
    elif kind == "footsteps":
        gap = int(fs / np.random.uniform(1.5, 2.5))
        for i in range(0, len(t), gap):
            w = int(0.08*fs)
            if i+w < len(t):
                s[i:i+w] += np.random.uniform(0.4,1.5)*np.exp(-np.linspace(0,6,w))
    elif kind == "aftershock":
        for f in np.random.uniform(0.01, 0.08, 2):
            s += np.random.uniform(0.3,1.5)*np.sin(2*np.pi*f*t)
        s += 0.15*np.random.randn(len(t))
    elif kind == "wind":
        for f in np.random.uniform(0.05, 0.15, 2):
            s += np.random.uniform(0.2,0.8)*np.sin(2*np.pi*f*t)
        s += np.random.uniform(0.1,0.4)*np.random.randn(len(t))
    else:
        s = np.random.randn(len(t))
    return s

def synth_multi(bpms, fs=FS, dur=DUR):
    t   = np.linspace(0, dur, int(dur*fs))
    out = np.zeros(len(t))
    for b in bpms:
        out += synth_breath(b, fs, dur, amp=np.random.uniform(0.3,1.0),
                            noise=0.05)
    out += 0.05*np.random.randn(len(t))
    return out

def augment(sig):
    s  = sig.copy() * np.random.uniform(0.6, 1.4)
    s += np.random.uniform(-0.05, 0.05)
    s += np.random.uniform(0.01, 0.06)*np.random.randn(len(s))
    s  = np.roll(s, np.random.randint(0, max(1, len(s)//10)))
    return s

def feat(sig):
    f, _ = extract_features(sig, FS)
    return f

def dataset(sigs, labels, aug=2):
    X, y = [], []
    for s, l in zip(sigs, labels):
        X.append(feat(s)); y.append(l)
        for _ in range(aug):
            X.append(feat(augment(s))); y.append(l)
    return np.array(X, dtype=np.float32), np.array(y)


# ── Training ──────────────────────────────────────────────

def train_presence(quick, real=None):
    print("\n── Presence detector ──────────────────")
    sigs, labs = [], []
    n = 200 if quick else 500

    for bpm in range(6, 49, 2 if quick else 1):
        reps = max(1, n // 22)
        for _ in range(reps):
            sigs.append(synth_breath(bpm, noise=np.random.uniform(0.02,0.18)))
            labs.append(1)
    for _ in range(80 if quick else 200):
        r = np.random.uniform(8,32,np.random.randint(2,5))
        sigs.append(synth_multi(r)); labs.append(1)
    if real is not None:
        for s in real: sigs.append(s); labs.append(1)

    for nt in ["empty","machinery","footsteps","aftershock","wind","random"]:
        for _ in range(n):
            sigs.append(synth_noise(nt)); labs.append(0)

    X, y = dataset(sigs, labs, aug=1)
    m = Pipeline([('sc', StandardScaler()),
                  ('clf', GradientBoostingClassifier(
                    n_estimators=100 if quick else 250,
                    max_depth=4, learning_rate=0.08,
                    subsample=0.8, random_state=42))])
    cv = StratifiedKFold(5, shuffle=True, random_state=42)
    sc = cross_val_score(m, X, y, cv=cv, scoring='f1')
    print(f"   F1: {sc.mean():.3f} ± {sc.std():.3f}  n={len(y)}")
    m.fit(X, y)
    joblib.dump(m, os.path.join(MODELS_DIR, 'presence.pkl'))
    print("   ✓ presence.pkl")

def train_bpm(quick, real=None, real_bpms=None):
    print("\n── BPM regressor ───────────────────────")
    sigs, vals = [], []
    for bpm in range(6, 49):
        for _ in range(25 if quick else 70):
            s = synth_breath(bpm, noise=np.random.uniform(0.02,0.20))
            if np.random.rand() > 0.4:
                s += 0.3*synth_noise(np.random.choice(
                    ["empty","machinery","aftershock"]))
            sigs.append(s); vals.append(float(bpm))
    if real is not None and real_bpms is not None:
        for s, b in zip(real, real_bpms):
            sigs.append(s); vals.append(float(b))

    X, y = dataset(sigs, vals, aug=1)
    m = Pipeline([('sc', StandardScaler()),
                  ('reg', GradientBoostingRegressor(
                    n_estimators=100 if quick else 300,
                    max_depth=4, learning_rate=0.06,
                    subsample=0.8, random_state=42))])
    sc = cross_val_score(m, X, y, cv=5,
                          scoring='neg_mean_absolute_error')
    print(f"   MAE: {-sc.mean():.2f} ± {sc.std():.2f} BPM  n={len(y)}")
    m.fit(X, y)
    joblib.dump(m, os.path.join(MODELS_DIR, 'bpm.pkl'))
    print("   ✓ bpm.pkl")

def train_counter(quick):
    print("\n── Person counter ──────────────────────")
    sigs, labs = [], []
    n = 120 if quick else 300

    for nt in ["empty","machinery","footsteps","aftershock","wind","random"]:
        for _ in range(n//3): sigs.append(synth_noise(nt)); labs.append(0)
    for _ in range(n):
        sigs.append(synth_breath(np.random.uniform(8,35))); labs.append(1)
    for _ in range(n):
        r=np.random.uniform(8,35,2)
        while abs(r[0]-r[1])<2: r=np.random.uniform(8,35,2)
        sigs.append(synth_multi(r)); labs.append(2)
    for _ in range(n//2):
        r=np.random.uniform(8,32,np.random.randint(3,6))
        sigs.append(synth_multi(r)); labs.append(3)

    X, y = dataset(sigs, labs, aug=1)
    m = Pipeline([('sc', StandardScaler()),
                  ('clf', RandomForestClassifier(
                    n_estimators=100 if quick else 250,
                    max_depth=8, random_state=42, n_jobs=-1))])
    sc = cross_val_score(m, X, y, cv=5, scoring='accuracy')
    print(f"   Accuracy: {sc.mean():.3f} ± {sc.std():.3f}  n={len(y)}")
    m.fit(X, y)
    joblib.dump(m, os.path.join(MODELS_DIR, 'counter.pkl'))
    print("   ✓ counter.pkl")

def train_anomaly(quick):
    print("\n── Anomaly detector ────────────────────")
    normal = []
    n = 300 if quick else 800
    for _ in range(n//2):
        normal.append(feat(synth_noise("empty")))
        normal.append(feat(synth_breath(np.random.uniform(10,25))))

    X_n = np.array(normal)
    m   = Pipeline([('sc', StandardScaler()),
                    ('iso', IsolationForest(n_estimators=150,
                                            contamination=0.05,
                                            random_state=42, n_jobs=-1))])
    m.fit(X_n)

    anom = []
    for _ in range(150 if quick else 300):
        t   = np.linspace(0, DUR, int(DUR*FS))
        sig = np.zeros(len(t))
        for _ in range(np.random.randint(2,7)):
            c=np.random.randint(0,len(t)); w=np.random.randint(5,40)
            s=max(0,c-w); e=min(len(t),c+w)
            sig[s:e]+=np.random.uniform(2,10)*np.random.randn(e-s)
        sig+=0.4*np.random.randn(len(t))
        anom.append(feat(sig))
    X_a = np.array(anom)
    sc  = m.named_steps['sc']
    iso = m.named_steps['iso']
    ns  = iso.decision_function(sc.transform(X_n)).mean()
    as_ = iso.decision_function(sc.transform(X_a)).mean()
    print(f"   Normal: {ns:.4f}  Anomaly: {as_:.4f}  Sep: {ns-as_:.4f}")
    joblib.dump(m, os.path.join(MODELS_DIR, 'anomaly.pkl'))
    print("   ✓ anomaly.pkl")

def train_noise(quick):
    print("\n── Noise classifier ────────────────────")
    CLASSES = ["empty","machinery","footsteps","aftershock","wind","breathing"]
    sigs, labs = [], []
    n = 150 if quick else 400
    for i, cls in enumerate(CLASSES):
        for _ in range(n):
            if cls == "breathing":
                sigs.append(synth_breath(np.random.uniform(8,35),
                            noise=np.random.uniform(0.05,0.20)))
            else:
                sigs.append(synth_noise(cls))
            labs.append(i)

    X, y = dataset(sigs, labs, aug=1)
    m = Pipeline([('sc', StandardScaler()),
                  ('clf', RandomForestClassifier(
                    n_estimators=100 if quick else 200,
                    max_depth=7, random_state=42, n_jobs=-1))])
    sc = cross_val_score(m, X, y, cv=5, scoring='accuracy')
    print(f"   Accuracy: {sc.mean():.3f} ± {sc.std():.3f}  n={len(y)}")
    m.fit(X, y)
    joblib.dump(m, os.path.join(MODELS_DIR, 'noise.pkl'))
    joblib.dump({"classes": CLASSES},
                os.path.join(MODELS_DIR, 'noise_meta.pkl'))
    print("   ✓ noise.pkl")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument('--quick', action='store_true')
    p.add_argument('--real',  type=str, default=None)
    p.add_argument('--bpms', type=str, default=None)
    args = p.parse_args()

    real = np.load(args.real, allow_pickle=True) \
           if args.real and os.path.exists(args.real) else None
    bpms = np.load(args.bpms, allow_pickle=True) \
           if args.bpms and os.path.exists(args.bpms) else None

    print("="*45)
    print(f"  PulseFind v2 Model Trainer"
          f"  ({'QUICK' if args.quick else 'FULL'})")
    if real is not None:
        print(f"  Real data: {len(real)} windows")
    print("="*45)

    t0 = time.time()
    train_presence(args.quick, real)
    train_bpm(args.quick, real, bpms)
    train_counter(args.quick)
    train_anomaly(args.quick)
    train_noise(args.quick)
    print(f"\n  Done in {time.time()-t0:.1f}s → {MODELS_DIR}/\n")
