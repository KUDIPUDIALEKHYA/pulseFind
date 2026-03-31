# PulseFind v2 — Complete Setup Guide

## FIRST: Rename your project folder
If your folder path has spaces (e.g. "vs codes"), rename it now.
Spaces in paths break PowerShell. Use: `C:\Users\yourname\pulsefind`

---

## Step 1 — Install Python dependencies

```bash
cd pulsefind2
pip install -r requirements.txt
```

---

## Step 2 — Install Arduino IDE + ESP32 support

1. Download Arduino IDE 2.x from https://arduino.cc/en/software
2. File → Preferences → Additional boards manager URLs, paste:
   `https://raw.githubusercontent.com/espressif/arduino-esp32/gh-pages/package_esp32_index.json`
3. Tools → Board → Boards Manager → search "esp32" → install
   **"esp32 by Espressif Systems" version 2.0.17**
   ⚠️  MUST be 2.0.x — NOT 3.x

4. Install CH340 driver (Windows):
   https://www.wch-ic.com/downloads/CH341SER_EXE.html

---

## Step 3 — Flash receiver (ESP32 #2)

1. Connect ESP32 #2 via USB
2. Open `firmware/receiver/receiver.ino` in Arduino IDE
3. Tools → Board → ESP32 Dev Module
4. Tools → CPU Frequency → 240 MHz
5. Tools → Port → select receiver's COM port
6. Upload
7. Open Serial Monitor at 921600 baud
8. You should see: `[RX] PulseFind Receiver v2` and `AP: PulseFind`

---

## Step 4 — Flash transmitter (ESP32 #1)

1. Keep receiver connected, connect ESP32 #1 via USB hub
2. Open `firmware/transmitter/transmitter.ino`
3. Tools → Port → select transmitter's port (different from receiver)
4. Upload
5. Serial Monitor for transmitter (115200 baud):
   Should show: `[TX] Connected. IP=192.168.4.2`

---

## Step 5 — Verify CSI data flowing

Switch Serial Monitor back to receiver port (921600 baud).
You should see JSON lines like:
```
{"t":1234,"s":50,"r":-48,"nf":-95,"n":32,"d":[3,-2,1,5,...]}
```
If you see these — hardware is working perfectly.

---

## Step 6 — Run the system

### Option A — Auto (recommended)
```bash
python run.py
```
This auto-detects your COM port, trains models if needed, and starts everything.

### Option B — Specify port manually
```bash
python run.py --port COM3       # Windows
python run.py --port /dev/ttyUSB0  # Linux/Mac
```

### Option C — Demo mode (no ESP32)
```bash
python run.py --demo
```

---

## Step 7 — Start the dashboard

```bash
cd frontend
npm install        # first time only
npm run dev
```

Open: **http://localhost:5173**

---

## Step 8 — Calibrate (do this at your demo location)

1. Clear the area around the ESP32s (no people nearby)
2. In the dashboard click **"Start (30s)"**
3. Wait 30 seconds — system learns the environment baseline
4. Models retrain automatically → depth accuracy improves significantly

---

## Physical setup

```
[Wall or rubble]

 ESP32 TX ──WiFi──► [WALL/RUBBLE] ──WiFi──► ESP32 RX
     |                  [SURVIVOR]               |
  USB cable                                  USB cable
     |                                           |
     └───────────── USB Hub ────────────────────┘
                         |
                      Laptop
                   (python run.py)
```

- TX and RX face the same wall, 0.5–2m apart
- Survivor should be 0.3–4m behind the wall
- Avoid metal objects between ESPs and wall

---

## Troubleshooting

**Buffer stuck at 0 / not filling:**
1. Close Arduino Serial Monitor (it locks the COM port)
2. Run: `python run.py` — it auto-detects the port
3. If still failing, check port manually:
   ```python
   python -c "import serial.tools.list_ports; [print(p) for p in serial.tools.list_ports.comports()]"
   ```

**"path not recognized" error on Windows:**
- Your folder path has spaces → rename folder to remove spaces
- Always use `python run.py` instead of uvicorn directly

**Upload fails in Arduino:**
- Hold BOOT button on ESP32 while clicking Upload
- Release when you see "Connecting..." in console

**Transmitter not connecting to receiver:**
- Check receiver Serial Monitor shows `AP: PulseFind`
- Both must use same SSID "PulseFind" and password "rescue2024"

**Dashboard shows "DEMO MODE" when ESP32 is connected:**
- `python run.py` auto-detects — make sure ESP32 is plugged in before running
- Or specify manually: `python run.py --port COM3`

**Models missing:**
```bash
python run.py --train
```
Or directly: `python models/train_models.py --quick`
