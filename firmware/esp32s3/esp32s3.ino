// ECO ESP32-S3 USB 诊断与授权语音/拍照终端。默认板型禁用所有外围引脚。
#include <Arduino.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <WiFi.h>
#include <WebSocketsClient.h>
#include <esp_ota_ops.h>
#include <time.h>
#include "drivers.h"

using namespace eco;

struct DeviceIdentity {
  String ssid, wifiSecret, host, token, ca, ntp;
  uint16_t port = 443;
  bool load() {
    Preferences nvs;
    if (!nvs.begin("eco-device", true)) return false;
    ssid = nvs.getString("ssid"); wifiSecret = nvs.getString("wifi");
    host = nvs.getString("host"); token = nvs.getString("token");
    ca = nvs.getString("ca"); ntp = nvs.getString("ntp"); port = nvs.getUShort("port",443);
    nvs.end();
    return ssid.length() && host.length() && token.length() >= 20 && ca.startsWith("-----BEGIN CERTIFICATE-----");
  }
};
DeviceIdentity identity;
BoardMedia media;
WebSocketsClient socketClient;
PlaybackBuffer<12> playback;

struct Diagnostics {
  void print() {
    const esp_partition_t *running = esp_ota_get_running_partition();
    const esp_partition_t *next = esp_ota_get_next_update_partition(nullptr);
    Serial.printf("profile=%s firmware=%s flash=%u psram=%u freeHeap=%u runningBytes=%u slotBytes=%u otaEnabled=0\n",
                  BoardConfig::Version,BoardConfig::Firmware,ESP.getFlashChipSize(),ESP.getPsramSize(),
                  ESP.getFreeHeap(),running ? running->size:0,next ? next->size:0);
  }
} diagnostics;

struct EventManager {
  State state = State::OFFLINE;
  bool connected = false, listenRequested = false, photoRequested = false, playAuthorized = false;
  bool peerFinished = false, cameraSending = false;
  uint32_t audioSeq = 0, photoSeq = 0;
  uint8_t frame[4+AudioConfig::FrameBytes], photoFrame[4+CameraConfig::Chunk];
  int16_t samples[AudioConfig::Samples];
  size_t filled = 0, imageSize = 0, imageOffset = 0;
  const uint8_t *image = nullptr;
  void release() {
    media.stopMic(); media.stopSpeaker();
    if (image) media.releaseJpeg();
    image = nullptr; media.captureIndicator(false);
    playback.clear(); listenRequested = photoRequested = playAuthorized = false;
    peerFinished = cameraSending = false; filled = 0;
  }
  void interrupt(bool notify) {
    release();
    state = connected ? State::INTERRUPTED : State::OFFLINE;
    if (notify && connected) socketClient.sendTXT("{\"type\":\"cancel\"}");
  }
} events;

struct Network {
  bool hasProfile = false, started = false, clockRequested = false;
  uint32_t lastBeat = 0, backoff = 1000;
  String headers;
  void credentials() {
    hasProfile = identity.load();
    if (hasProfile) {
      WiFi.persistent(false); WiFi.mode(WIFI_STA); WiFi.setAutoReconnect(true);
      WiFi.begin(identity.ssid.c_str(),identity.wifiSecret.c_str());
    }
  }
  void update() {
    if (!hasProfile) return;
    if (WiFi.status() != WL_CONNECTED) {
      if (events.connected) { events.connected = false; events.interrupt(false); }
      return;
    }
    if (!clockRequested && identity.ntp.length()) {
      configTime(0,0,identity.ntp.c_str());
      clockRequested = true;
    }
    if (time(nullptr)<1704067200) return;  // TLS 证书时效检查需要可信时钟
    if (!started) {
      headers = "Authorization: Bearer " + identity.token;
      socketClient.beginSslWithCA(identity.host.c_str(),identity.port,NetworkConfig::Path,identity.ca.c_str(),"eco.v1");
      socketClient.setExtraHeaders(headers.c_str());
      socketClient.setReconnectInterval(backoff);
      started = true;
    }
    socketClient.loop();
    if (events.connected && millis()-lastBeat >= NetworkConfig::HeartbeatMs) {
      lastBeat = millis(); socketClient.sendTXT("{\"type\":\"ping\"}");
    }
  }
} network;

void sendDocument(JsonDocument &doc) {
  String packed;
  serializeJson(doc,packed);
  if (!socketClient.sendTXT(packed)) events.interrupt(false);
}

void onWire(WStype_t type, uint8_t *payload, size_t bytes) {
  if (type == WStype_DISCONNECTED) {
    events.connected = false; events.interrupt(false);
    network.backoff = network.backoff >= 15000 ? NetworkConfig::BackoffMaxMs : network.backoff*2;
    socketClient.setReconnectInterval(network.backoff);
    return;
  }
  if (type == WStype_CONNECTED) {
    events.release(); events.connected = true; events.state = State::IDLE;
    network.backoff = 1000; socketClient.setReconnectInterval(1000);
    JsonDocument hello; hello["type"]="hello"; hello["firmware"]=BoardConfig::Firmware; sendDocument(hello);
    return;
  }
  if (type == WStype_BIN) {
    if (events.state == State::SPEAKING && !playback.push(payload,bytes)) events.interrupt(true);
    return;
  }
  if (type != WStype_TEXT || bytes > NetworkConfig::ControlLimit) return;
  JsonDocument message;
  if (deserializeJson(message,payload,bytes)) { events.interrupt(true); return; }
  String key = message["type"] | "";
  if (key == "error") {
    events.release(); events.state=State::ERROR;
    Serial.printf("ECO error: %s\n",message["code"] | "UNKNOWN");
    return;
  }
  if (key == "vision") {
    Serial.println(message["text"] | "");  // 只向主动拍照的本机串口展示
    return;
  }
  if (key != "state") return;
  String state = message["state"] | "";
  if (state == "LISTENING" && events.listenRequested) {
    if (!media.captureIndicator(true) || !media.startMic(AudioConfig::InputRate)) {
      events.interrupt(true); return;
    }
    events.audioSeq = 0; events.filled=0; events.state=State::LISTENING;
  } else if (state == "CAPTURING" && events.photoRequested && events.image) {
    events.cameraSending=true;
  } else if (state == "PROCESSING") {
    media.stopMic(); media.captureIndicator(false); events.state=State::PROCESSING;
  } else if (state == "SPEAKING" && events.playAuthorized) {
    unsigned rate = message["sample_rate"] | 0;
    if ((rate<8000 || rate>48000) || !media.startSpeaker(rate)) { events.interrupt(true); return; }
    events.state=State::SPEAKING; events.peerFinished=false; playback.clear();
  } else if (state == "INTERRUPTED" || state == "ERROR") {
    events.interrupt(false);
  } else if (state == "IDLE") {
    if (events.state==State::SPEAKING) events.peerFinished=true;
    else { events.release(); events.state=State::IDLE; }
  }
}

void mediaTick() {
  if (!events.connected) return;
  if (events.state == State::LISTENING) {
    size_t remaining = AudioConfig::Samples-events.filled;
    size_t n = media.readMic(events.samples+events.filled,remaining);
    if (n>remaining) { events.interrupt(true); return; }
    events.filled += n;
    if (events.filled==AudioConfig::Samples) {
      sequence(events.frame,events.audioSeq++);
      memcpy(events.frame+4,events.samples,AudioConfig::FrameBytes);
      if (!socketClient.sendBIN(events.frame,sizeof(events.frame))) events.interrupt(true);
      events.filled=0;
      if (events.audioSeq >= 1500 && events.state==State::LISTENING) {
        media.stopMic(); media.captureIndicator(false); events.state=State::PROCESSING;
        socketClient.sendTXT("{\"type\":\"stop\"}");
      }
    }
  } else if (events.cameraSending && events.image) {
    size_t left = events.imageSize-events.imageOffset;
    size_t n = left < CameraConfig::Chunk ? left : CameraConfig::Chunk;
    sequence(events.photoFrame,events.photoSeq++);
    memcpy(events.photoFrame+4,events.image+events.imageOffset,n);
    if (!socketClient.sendBIN(events.photoFrame,n+4)) { events.interrupt(true); return; }
    events.imageOffset+=n;
    if (events.imageOffset == events.imageSize) {
      media.releaseJpeg(); events.image=nullptr; media.captureIndicator(false); events.cameraSending=false;
    }
  } else if (events.state==State::SPEAKING) {
    playback.play(media);
    if (events.peerFinished && playback.empty() && media.speakerDrained()) {
      events.release(); events.state=State::IDLE;
    }
  }
}

bool tokenSafe(const String& value) {
  if (value.length()<20 || value.length()>256) return false;
  for (unsigned i=0; i<value.length(); ++i) {
    char c=value[i];
    if (!(isalnum((unsigned char)c) || c=='_' || c=='-')) return false;
  }
  return true;
}

void provision(JsonDocument& cmd) {
  String host=cmd["host"] | "", ca=cmd["ca_pem"] | "", token=cmd["token"] | "";
  String ntp=cmd["ntp"] | "", ssid=cmd["ssid"] | "";
  unsigned port=cmd["port"] | 443;
  bool validHost=host.length()>0 && host.length()<=253;
  for (unsigned i=0;i<host.length();++i) validHost &= isalnum((unsigned char)host[i]) || host[i]=='.' || host[i]=='-';
  if (!validHost || !port || port>65535 || !ssid.length() || ssid.length()>32 ||
      !tokenSafe(token) || !ca.startsWith("-----BEGIN CERTIFICATE-----") ||
      ca.indexOf("-----END CERTIFICATE-----")<0 || !ntp.length() || ntp.length()>253) {
    Serial.println("INVALID_CONFIG"); return;
  }
  Preferences prefs;
  if (!prefs.begin("eco-device",false)) { Serial.println("NVS_ERROR"); return; }
  bool ok = prefs.putString("ssid",ssid)>0 && prefs.putString("host",host)>0 &&
            prefs.putString("ca",ca)>0 && prefs.putString("token",token)>0 &&
            prefs.putString("ntp",ntp)>0 && prefs.putUShort("port",port)>0;
  String pass=cmd["wifi_password"] | "";
  prefs.putString("wifi",pass);
  ok &= prefs.getString("wifi")==pass;
  prefs.end(); Serial.println(ok?"SAVED_RESTART_MANUALLY":"NVS_ERROR");
}

void localCommand(JsonDocument &doc) {
  String command=doc["cmd"] | "";
  if (command=="diagnostics") { diagnostics.print(); return; }
  if (command=="provision") { provision(doc); return; }
  if (command=="cancel") { events.interrupt(true); return; }
  if (command=="stop" && events.state==State::LISTENING) {
    media.stopMic(); media.captureIndicator(false); events.state=State::PROCESSING;
    socketClient.sendTXT("{\"type\":\"stop\"}"); return;
  }
  bool camera=command=="photo";
  if (!camera && command!="listen") { Serial.println("UNKNOWN_COMMAND"); return; }
  if (!events.connected || events.state!=State::IDLE || events.listenRequested || events.photoRequested) {
    Serial.println("OFFLINE_OR_BUSY"); return;
  }
  if (!media.available(camera)) { Serial.println("PROFILE_UNVERIFIED"); return; }
  JsonDocument turn;
  turn["type"]=camera?"capture":"start";
  const char *fields[]={"model","authorized_models"};
  for (auto field:fields) if (!doc[field].isNull()) turn[field]=doc[field];
  if (camera) {
    if (!media.captureIndicator(true) || !media.singleJpeg(events.image,events.imageSize) ||
        !events.image || !events.imageSize || events.imageSize>CameraConfig::MaxJpeg) {
      events.interrupt(false); events.state=State::IDLE; Serial.println("PHOTO_FAILED"); return;
    }
    bool readback=doc["readback"] | false;
    turn["bytes"]=events.imageSize; turn["question"]=doc["question"] | "看看这个是什么。";
    turn["readback"]=readback;
    events.imageOffset=events.photoSeq=0; events.photoRequested=true; events.playAuthorized=readback;
  } else {
    turn["sample_rate"]=AudioConfig::InputRate; turn["channels"]=1; turn["encoding"]="pcm_s16le";
    if (!doc["asr_model"].isNull()) turn["asr_model"]=doc["asr_model"];
    events.listenRequested=events.playAuthorized=true;
  }
  if (!doc["tts_model"].isNull()) turn["tts_model"]=doc["tts_model"];
  sendDocument(turn);
}

void setup() {
  Serial.begin(115200);
  diagnostics.print();
  socketClient.onEvent(onWire);
  network.credentials();
}
void loop() {
  static String line;
  static bool overflow=false;
  for (unsigned i=0;i<128 && Serial.available();++i) {
    char c=(char)Serial.read();
    if (c=='\n') {
      JsonDocument input;
      if (!overflow && !deserializeJson(input,line)) localCommand(input);
      else Serial.println("INPUT_INVALID");
      line=""; overflow=false;
    } else if (line.length()<NetworkConfig::ControlLimit && !overflow) line+=c;
    else overflow=true;
  }
  network.update(); mediaTick(); delay(1);
}
