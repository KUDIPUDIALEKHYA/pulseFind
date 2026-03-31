"""
PulseFind v2 — run.py
Single launcher. Run this instead of uvicorn directly.
Fixes the path-with-spaces issue on Windows.

Usage:
  python run.py              # auto-detect COM port
  python run.py --port COM3  # specify port
  python run.py --demo       # force demo mode
  python run.py --train      # retrain models first, then run
"""

import os, sys, subprocess, argparse, time, threading

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "backend")
MODELS  = os.path.join(HERE, "models")
VENV_PY = sys.executable  # uses whatever python ran this script


def find_port():
    """Find ESP32 port without importing serial at top level."""
    try:
        import serial.tools.list_ports
        KEYS = ["cp210","ch340","ch341","ftdi","uart","usb serial",
                "espressif","esp32","silicon labs"]
        for p in serial.tools.list_ports.comports():
            combo = ((p.description or "")+(p.manufacturer or "")
                     +(p.hwid or "")).lower()
            if any(k in combo for k in KEYS):
                print(f"[run] Found ESP32 on: {p.device} ({p.description})")
                return p.device
        # Fallback to first port
        ports = list(serial.tools.list_ports.comports())
        if ports:
            print(f"[run] Using first available port: {ports[0].device}")
            return ports[0].device
    except ImportError:
        print("[run] pyserial not installed — cannot auto-detect port")
    return None


def run_training():
    print("\n[run] Training models (--quick)...")
    script = os.path.join(MODELS, "train_models.py")
    result = subprocess.run(
        [VENV_PY, script, "--quick"],
        cwd=HERE
    )
    if result.returncode != 0:
        print("[run] Training failed. Check errors above.")
        sys.exit(1)
    print("[run] Training complete.\n")


def start_server(port_env: str):
    """Start uvicorn in a subprocess from the backend directory."""
    env = os.environ.copy()
    if port_env:
        env["PULSEFIND_PORT"] = port_env
        print(f"[run] Starting server with port: {port_env}")
    else:
        env.pop("PULSEFIND_PORT", None)
        print("[run] Starting server in DEMO MODE")

    # Use uvicorn module directly — avoids PATH/space issues
    cmd = [VENV_PY, "-m", "uvicorn", "server:app",
           "--port", "8000", "--host", "0.0.0.0"]

    proc = subprocess.Popen(cmd, cwd=BACKEND, env=env)
    return proc


def print_instructions(demo: bool, port: str):
    print("\n" + "="*55)
    print("  PulseFind v2 is running!")
    print("="*55)
    if demo:
        print("  Mode   : DEMO (synthetic data)")
    else:
        print(f"  Mode   : LIVE  (port: {port})")
    print("  Backend: http://localhost:8000")
    print("  Status : http://localhost:8000/status")
    print()
    print("  Dashboard:")
    print("    cd frontend")
    print("    npm install  (first time only)")
    print("    npm run dev")
    print("    Open: http://localhost:5173")
    print()
    print("  Calibration: POST http://localhost:8000/calibrate/start")
    print("  Or click 'Start calibration' in the dashboard.")
    print()
    print("  Press Ctrl+C to stop.")
    print("="*55 + "\n")


def main():
    ap = argparse.ArgumentParser(description="PulseFind v2 launcher")
    ap.add_argument("--port",  default=None,
                    help="Serial port (e.g. COM3, /dev/ttyUSB0). "
                         "Auto-detected if not given.")
    ap.add_argument("--demo",  action="store_true",
                    help="Force demo mode (no ESP32 needed)")
    ap.add_argument("--train", action="store_true",
                    help="Retrain models before starting")
    args = ap.parse_args()

    print("\n  PulseFind v2\n")

    # Check models exist
    required = ["presence.pkl","bpm.pkl","counter.pkl",
                "anomaly.pkl","noise.pkl"]
    missing  = [f for f in required
                if not os.path.exists(os.path.join(MODELS, f))]

    if missing or args.train:
        if missing:
            print(f"[run] Models missing: {missing}")
        run_training()

    # Determine port
    if args.demo:
        port_env = ""
    elif args.port:
        port_env = args.port
    else:
        detected = find_port()
        if detected:
            port_env = detected
        else:
            print("[run] No ESP32 found — starting in DEMO MODE")
            port_env = ""

    server = start_server(port_env)
    time.sleep(2)  # let server start

    print_instructions(port_env == "", port_env)

    try:
        server.wait()
    except KeyboardInterrupt:
        print("\n[run] Stopping...")
        server.terminate()
        server.wait()
        print("[run] Done.")


if __name__ == "__main__":
    main()
