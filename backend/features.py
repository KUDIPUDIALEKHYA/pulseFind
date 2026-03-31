"""
PulseFind v2 — features.py
Single source of truth for feature extraction.
Imported by csi_processor.py, train_models.py, and ai_engine.py.
Guarantees training and inference use identical features.
"""

import numpy as np
from scipy import signal as sp

FS             = 20      # sample rate Hz — must match firmware HZ
WINDOW_SEC     = 15      # analysis window seconds
WINDOW_SAMPLES = FS * WINDOW_SEC   # 300
BREATH_LO      = 0.1     # Hz = 6 bpm
BREATH_HI      = 0.8     # Hz = 48 bpm
HEART_LO       = 0.8
HEART_HI       = 3.0
N_FEATURES     = 20      # feature vector length


def butter_bandpass(lo, hi, fs=FS, order=4):
    nyq  = fs / 2.0
    b, a = sp.butter(order, [lo / nyq, min(hi / nyq, 0.99)], btype='band')
    return b, a


# Pre-built filters — computed once at import
_B_BR, _A_BR = butter_bandpass(BREATH_LO, BREATH_HI, FS)
_B_HR, _A_HR = butter_bandpass(HEART_LO,  HEART_HI,  FS)


def iq_to_amplitude(raw_iq: list) -> float:
    """
    ESP32 CSI buffer: Q0,I0,Q1,I1,...
    Returns mean amplitude of middle 60% of subcarriers.
    Edge subcarriers are noisier due to guard bands.
    """
    arr = np.array(raw_iq, dtype=np.float32)
    if len(arr) < 4:
        return 0.0
    if len(arr) % 2:
        arr = arr[:-1]
    Q = arr[0::2]
    I = arr[1::2]
    amps = np.sqrt(I**2 + Q**2)
    n    = len(amps)
    keep = max(1, int(n * 0.6))
    s    = (n - keep) // 2
    return float(np.mean(amps[s:s + keep]))


def extract_features(amp: np.ndarray, fs: float = FS):
    """
    Extract 20 features from an amplitude window.
    Returns (feature_vector[20], breath_signal[n])

    Feature index map:
      0  bio_ratio        power in 0.1-0.8 Hz band
      1  hr_ratio         power in 0.8-3.0 Hz band
      2  noise_ratio      power above 3 Hz
      3  dom_freq         dominant freq in bio band (Hz)
      4  dom_power        normalised peak power
      5  spectral_entropy
      6  ptp              peak-to-peak
      7  zcr              zero crossing rate
      8  variance
      9  autocorr         autocorr at breathing lag
     10  skewness
     11  kurtosis
     12  slow_power       0.10-0.30 Hz
     13  mid_power        0.20-0.50 Hz
     14  fast_power       0.40-0.80 Hz
     15  n_bio_peaks      peaks in bio band (capped 5)
     16  rms
     17  hf_power         1.5-4.5 Hz (structural)
     18  breath_regularity autocorr at 2× breathing lag
     19  signal_snr       bio_power / noise_power
    """
    x = np.array(amp, dtype=np.float64)
    x = sp.detrend(x)

    std = np.std(x)
    if std < 1e-10:
        empty = np.zeros(N_FEATURES, dtype=np.float32)
        return empty, x

    xn = x / std  # normalised

    # Breathing-filtered signal (returned for display)
    try:
        breath_sig = sp.filtfilt(_B_BR, _A_BR, xn)
    except Exception:
        breath_sig = xn.copy()

    # Spectral analysis
    n     = len(xn)
    fft   = np.abs(np.fft.rfft(xn * np.hanning(n))) ** 2
    freqs = np.fft.rfftfreq(n, d=1.0 / fs)
    total = np.sum(fft) + 1e-12

    def bp(lo, hi):
        m = (freqs >= lo) & (freqs <= hi)
        return float(np.sum(fft[m]) / total) if m.any() else 0.0

    bio_ratio   = bp(0.1, 0.8)
    hr_ratio    = bp(0.8, 3.0)
    noise_ratio = bp(3.0, fs / 2)
    slow_power  = bp(0.1, 0.3)
    mid_power   = bp(0.2, 0.5)
    fast_power  = bp(0.4, 0.8)
    hf_power    = bp(1.5, 4.5)

    # Dominant frequency
    bio_mask = (freqs >= 0.1) & (freqs <= 0.8)
    if bio_mask.any():
        bf       = fft.copy(); bf[~bio_mask] = 0
        pidx     = int(np.argmax(bf))
        dom_freq = float(freqs[pidx])
        dom_pow  = float(fft[pidx] / total)
    else:
        dom_freq = dom_pow = 0.0

    # Spectral entropy
    p = fft / total; p = p[p > 0]
    spec_ent = float(-np.sum(p * np.log2(p + 1e-12)))

    # Time domain
    ptp      = float(np.ptp(xn))
    zcr      = float(np.sum(np.diff(np.sign(xn)) != 0)) / n
    variance = float(np.var(xn))
    rms      = float(np.sqrt(np.mean(xn ** 2)))
    dev      = xn - np.mean(xn)
    skew     = float(np.mean(dev**3) / (float(np.std(xn))**3 + 1e-10))
    kurt     = float(np.mean(dev**4) / (float(np.std(xn))**4 + 1e-10))

    # Autocorrelation at breathing lag
    try:
        lag  = max(1, min(int(fs / max(dom_freq, 0.01)), n - 1))
        ac1  = float(np.corrcoef(xn[:-lag], xn[lag:])[0, 1])
        ac1  = 0.0 if not np.isfinite(ac1) else ac1
        lag2 = min(lag * 2, n - 1)
        ac2  = float(np.corrcoef(xn[:-lag2], xn[lag2:])[0, 1]) if lag2 < n else 0.0
        ac2  = 0.0 if not np.isfinite(ac2) else ac2
    except Exception:
        ac1 = ac2 = 0.0

    # Number of bio-band peaks
    if bio_mask.any():
        bf2 = fft.copy(); bf2[~bio_mask] = 0
        pks, _ = sp.find_peaks(bf2, height=np.max(bf2) * 0.2)
        n_peaks = min(int(len(pks)), 5)
    else:
        n_peaks = 0

    # SNR
    snr = bio_ratio / (noise_ratio + 1e-10)

    feat = np.array([
        bio_ratio, hr_ratio, noise_ratio,
        dom_freq,  dom_pow,  spec_ent,
        ptp,       zcr,      variance,
        ac1,       skew,     kurt,
        slow_power, mid_power, fast_power,
        float(n_peaks), rms, hf_power,
        ac2,       snr
    ], dtype=np.float32)

    return feat, breath_sig


def estimate_depth(rssi: float, rssi_baseline: float,
                   noise_floor: float = -95.0) -> dict:
    """
    Estimate approximate distance/depth from RSSI delta.

    Uses simplified indoor path loss + material attenuation:
      PL = PL0 + 10*n*log10(d) + sum(material_loss)

    Returns dict with:
      distance_m   — estimated metres TX→survivor→RX path
      depth_m      — estimated burial depth (half of total path extra loss)
      confidence   — 0-1 how reliable the estimate is
      signal_pct   — signal strength as percentage
    """
    rssi          = float(rssi)
    rssi_baseline = float(rssi_baseline)

    # Signal strength percentage (capped)
    signal_pct = float(np.clip(
        (rssi - noise_floor) / (-noise_floor) * 100, 0, 100))

    # RSSI delta from baseline = attenuation from intervening material
    delta = rssi_baseline - rssi   # positive = more loss = deeper

    # Empirical attenuation constants (dB per 10cm):
    #   Dry concrete/brick : ~3-5 dB / 10cm
    #   Rubble mix         : ~2-4 dB / 10cm
    # We use 3.5 dB/10cm as a middle estimate
    DB_PER_10CM = 3.5

    # Convert delta to depth
    if delta > 0:
        depth_cm = (delta / DB_PER_10CM) * 10.0
    else:
        depth_cm = 0.0

    depth_m    = float(np.clip(depth_cm / 100.0, 0.0, 8.0))

    # Confidence: high when delta is meaningful and signal is decent
    if signal_pct > 50 and delta > 2:
        confidence = min(0.85, 0.4 + (signal_pct / 200))
    elif signal_pct > 20:
        confidence = 0.40
    else:
        confidence = 0.15

    # Total estimated path length using free-space path + material
    # Rough estimate: baseline separation + burial depth
    distance_m = float(np.clip(depth_m + 0.5, 0.1, 10.0))

    return {
        "distance_m":   round(distance_m, 2),
        "depth_m":      round(depth_m,    2),
        "confidence":   round(confidence, 2),
        "signal_pct":   round(signal_pct, 1),
        "rssi_delta":   round(delta, 1),
    }
