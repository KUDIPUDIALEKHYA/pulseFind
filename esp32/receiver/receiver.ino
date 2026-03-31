/*
 * PulseFind v2 — RECEIVER
 * Board  : ESP32 Dev Module
 * Package: esp32 by Espressif 2.0.17  ← MUST be 2.0.x not 3.x
 * CPU    : 240 MHz
 * Baud   : 921600
 *
 * Creates a WiFi AP. Transmitter connects and sends UDP.
 * For each UDP packet the WiFi driver fires the CSI callback.
 * We extract I/Q data + RSSI, serialize as one JSON line,
 * and stream to laptop via USB serial at 921600 baud.
 *
 * JSON format (one line per packet):
 * {"t":ms,"s":seq,"r":rssi,"n":subcarriers,"d":[I,Q,I,Q,...]}
 */

#include <WiFi.h>
#include <WiFiUdp.h>
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"

// ── Config ───────────────────────────────────────────────
const char* SSID   = "PulseFind";
const char* PASS   = "rescue2024";
const int   PORT   = 4210;
const int   BAUD   = 921600;
#define     MAXSUB  64       // subcarrier pairs to capture
#define     QDEPTH  100      // queue depth
// ─────────────────────────────────────────────────────────

typedef struct {
  uint32_t ts;
  uint32_t seq;
  int8_t   rssi;
  int8_t   noise_floor;
  uint8_t  ch;
  int8_t   buf[MAXSUB * 2];
  uint8_t  len;
} csi_pkt_t;

QueueHandle_t Q;
volatile uint32_t total_pkts = 0;
volatile uint32_t dropped    = 0;

// ── CSI callback — fires from WiFi driver ISR ────────────
// IRAM_ATTR keeps it in fast memory. NEVER Serial.print here.
static void IRAM_ATTR on_csi(void* ctx, wifi_csi_info_t* info) {
  if (!info || !info->buf) return;

  csi_pkt_t p;
  p.ts          = millis();
  p.seq         = total_pkts++;
  p.rssi        = info->rx_ctrl.rssi;
  p.noise_floor = info->rx_ctrl.noise_floor;
  p.ch          = info->rx_ctrl.channel;
  p.len         = (uint8_t)min((int)info->len, MAXSUB * 2);
  memcpy(p.buf, info->buf, p.len);

  BaseType_t woken = pdFALSE;
  if (xQueueSendFromISR(Q, &p, &woken) != pdTRUE) dropped++;
  if (woken) portYIELD_FROM_ISR();
}

// ── Serial writer task — core 0 ──────────────────────────
void writer_task(void* arg) {
  csi_pkt_t p;
  static char line[2048];

  for (;;) {
    if (!xQueueReceive(Q, &p, portMAX_DELAY)) continue;

    int pos = snprintf(line, sizeof(line),
      "{\"t\":%lu,\"s\":%lu,\"r\":%d,\"nf\":%d,\"n\":%d,\"d\":[",
      (unsigned long)p.ts,
      (unsigned long)p.seq,
      (int)p.rssi,
      (int)p.noise_floor,
      (int)(p.len / 2));

    for (int i = 0; i < p.len && pos < (int)sizeof(line) - 12; i++) {
      pos += snprintf(line + pos, sizeof(line) - pos,
                      "%d%s", (int)p.buf[i],
                      (i < p.len - 1) ? "," : "");
    }
    pos += snprintf(line + pos, sizeof(line) - pos, "]}\n");
    Serial.print(line);
  }
}

// ── UDP listener task — keeps socket alive ───────────────
WiFiUDP udp;
void udp_task(void* arg) {
  udp.begin(PORT);
  uint8_t buf[256];
  for (;;) {
    int n = udp.parsePacket();
    if (n > 0) udp.read(buf, min(n, 256));
    vTaskDelay(1 / portTICK_PERIOD_MS);
  }
}

void setup() {
  Serial.begin(BAUD);
  delay(200);

  Serial.println("\n[RX] PulseFind Receiver v2");
  Serial.printf("[RX] MAC: %s\n", WiFi.macAddress().c_str());

  Q = xQueueCreate(QDEPTH, sizeof(csi_pkt_t));
  if (!Q) { Serial.println("[RX] FATAL: queue alloc failed"); for(;;); }

  // Start AP on channel 6
  WiFi.mode(WIFI_AP);
  WiFi.softAP(SSID, PASS, 6, 0, 4);
  Serial.printf("[RX] AP: %s  IP: %s\n", SSID,
                WiFi.softAPIP().toString().c_str());

  // Configure CSI
  wifi_csi_config_t cfg = {};
  cfg.lltf_en           = true;
  cfg.htltf_en          = true;
  cfg.stbc_htltf2_en    = true;
  cfg.ltf_merge_en      = true;
  cfg.channel_filter_en = true;
  cfg.manu_scale        = false;

  ESP_ERROR_CHECK(esp_wifi_set_csi_config(&cfg));
  ESP_ERROR_CHECK(esp_wifi_set_csi_rx_cb(on_csi, NULL));
  ESP_ERROR_CHECK(esp_wifi_set_csi(true));

  // Writer on core 0 (WiFi lives on core 1)
  xTaskCreatePinnedToCore(writer_task, "writer", 8192, NULL, 5, NULL, 0);
  // UDP listener on core 1
  xTaskCreatePinnedToCore(udp_task, "udp", 4096, NULL, 4, NULL, 1);

  Serial.println("[RX] Ready. Waiting for transmitter...");
  Serial.println("[RX] DATA_START");
}

void loop() {
  // Heartbeat every 3s — Python uses this to confirm connection
  static uint32_t last = 0;
  if (millis() - last > 3000) {
    last = millis();
    uint8_t stations = WiFi.softAPgetStationNum();
    Serial.printf("[RX] HEARTBEAT stations=%d pkts=%lu dropped=%lu q=%d\n",
      (int)stations, (unsigned long)total_pkts,
      (unsigned long)dropped,
      (int)uxQueueMessagesWaiting(Q));
  }
  delay(50);
}
