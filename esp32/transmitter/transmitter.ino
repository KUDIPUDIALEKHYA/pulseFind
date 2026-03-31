/*
 * PulseFind v2 — TRANSMITTER
 * Board  : ESP32 Dev Module
 * Package: esp32 by Espressif 2.0.17  ← MUST be 2.0.x not 3.x
 * CPU    : 240 MHz
 *
 * Connects to the receiver's WiFi AP and sends fixed-size
 * UDP packets at 20 Hz. Fixed packet size = consistent CSI.
 */

#include <WiFi.h>
#include <WiFiUdp.h>

// ── Must match receiver exactly ──────────────────────────
const char* SSID      = "PulseFind";
const char* PASS      = "rescue2024";
const char* UDP_IP    = "192.168.4.255";
const int   UDP_PORT  = 4210;
const int   HZ        = 20;
const int   PKT_SIZE  = 128;
// ─────────────────────────────────────────────────────────

WiFiUDP udp;
uint32_t seq = 0;
uint8_t  pkt[PKT_SIZE];

void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println("\n[TX] PulseFind Transmitter starting...");

  // Fixed payload pattern — keeps packet size constant
  for (int i = 0; i < PKT_SIZE; i++) pkt[i] = (uint8_t)(i & 0xFF);

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);   // disable power-save for stable timing

  Serial.printf("[TX] Connecting to %s", SSID);
  WiFi.begin(SSID, PASS);

  for (int i = 0; i < 40; i++) {
    if (WiFi.status() == WL_CONNECTED) break;
    delay(500);
    Serial.print(".");
  }

  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("\n[TX] FAILED — is receiver running? Rebooting in 5s...");
    delay(5000);
    ESP.restart();
  }

  Serial.printf("\n[TX] Connected. IP=%s\n", WiFi.localIP().toString().c_str());
  udp.begin(UDP_PORT);
  Serial.printf("[TX] Sending %d pkt/sec → %s:%d\n", HZ, UDP_IP, UDP_PORT);
}

void loop() {
  static uint32_t last = 0;
  uint32_t now = micros();

  if (now - last >= (1000000 / HZ)) {
    last = now;
    memcpy(pkt, &seq, 4);
    memcpy(pkt + 4, &now, 4);
    seq++;
    udp.beginPacket(UDP_IP, UDP_PORT);
    udp.write(pkt, PKT_SIZE);
    udp.endPacket();
  }
  delayMicroseconds(100);
}
