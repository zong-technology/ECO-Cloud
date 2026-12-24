// 只读诊断固件。仅从已配置的 LittleFS 读取设备身份，不格式化分区或驱动外设。
#include <Arduino.h>
#include <ArduinoJson.h>
#include <ESP8266WiFi.h>
#include <LittleFS.h>
#include <WebSocketsClient.h>
#include <time.h>

WebSocketsClient ws;
String headers, host, ca;
uint16_t port = 443;
bool configured = false, started = false, online = false;
uint32_t lastBeat, retryMs = 2000;

void onMessage(WStype_t event, uint8_t* payload, size_t length) {
  if (event == WStype_CONNECTED) {
    online = true;
    lastBeat = millis();
    retryMs = 2000;
    ws.sendTXT(R"({"protocol":"1.0","type":"hello","firmware":"eco8266-rc2"})");
  } else if (event == WStype_DISCONNECTED) {
    online = false;
    ws.setReconnectInterval(retryMs);
    if (retryMs < 32000) retryMs *= 2;
  } else if (event == WStype_TEXT && length <= 768) {
    JsonDocument msg;
    if (deserializeJson(msg, payload, length) || msg["protocol"]!="1.0") return;
    if (msg["type"]=="command" && msg["action"]=="report_status") {
      const char* id = msg["id"] | "";
      if (strlen(id)!=32 || strspn(id,"0123456789abcdef")!=32) return;
      JsonDocument report;
      report["type"]="status"; report["protocol"]="1.0";
      report["request_id"]=id; report["free_heap"]=ESP.getFreeHeap();
      report["uptime"]=millis()/1000; report["rssi"]=WiFi.RSSI();
      String output;
      serializeJson(report, output);
      ws.sendTXT(output);
    }
  }
}

void setup() {
  Serial.begin(115200);
  LittleFSConfig cfg;
  cfg.setAutoFormat(false);
  LittleFS.setConfig(cfg);
  if (!LittleFS.begin()) return;
  File file=LittleFS.open("/identity.json","r");
  if (!file || file.size()>6144) return;
  JsonDocument identity;
  if (deserializeJson(identity,file)) return;
  file.close();
  host=identity["host"].as<String>(); ca=identity["ca"].as<String>();
  port=identity["port"] | 443;
  const char* token=identity["token"] | "";
  const char* ntp=identity["ntp"] | "";
  const char* ssid=identity["ssid"] | "";
  if (!host.length() || !*ssid || !*ntp || !port || !ca.startsWith("-----BEGIN CERTIFICATE-----") ||
      strlen(token)<20 || strlen(token)>256 || strspn(token,"0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-_")!=strlen(token)) return;
  headers=String("Authorization: Bearer ")+token;
  WiFi.persistent(false); WiFi.mode(WIFI_STA); WiFi.setAutoReconnect(true);
  WiFi.begin(ssid,identity["wifi"] | "");
  configTime(0,0,ntp);
  configured=true;
}
void loop() {
  if (!configured || WiFi.status()!=WL_CONNECTED || time(nullptr)<1704067200) { delay(100); return; }
  if (!started) {
    ws.onEvent(onMessage);
    ws.beginSslWithCA(host.c_str(),port,"/ws/v1/device",ca.c_str(),"eco.v1");
    ws.setExtraHeaders(headers.c_str());
    ws.setReconnectInterval(retryMs);
    started=true;
  }
  ws.loop();
  if (online && millis()-lastBeat>=20000) {
    lastBeat=millis();
    ws.sendTXT(R"({"protocol":"1.0","type":"ping"})");
  }
}
