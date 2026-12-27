#include "wifi_portal.h"
#include <ArduinoJson.h>
#include <SD.h>
#include <WiFi.h>
#include <time.h>

namespace xlq::net {

static constexpr const char* kApSsid = "XinLiQiu-v32";

void WifiPortal::begin(DeviceConfig* cfg, RuntimeState* state, storage::SdRecorder* sd) {
    cfg_ = cfg;
    state_ = state;
    sd_ = sd;

    WiFi.setHostname(cfg_->deviceName);
    WiFi.setSleep(true); // Modem sleep saves ~45mA in STA idle

    if (strlen(cfg_->wifiSsid) > 0) {
        WiFi.mode(WIFI_STA);
        WiFi.begin(cfg_->wifiSsid, cfg_->wifiPass);
        lastWifiTryMs_ = millis();
    } else {
        // Unconfigured fresh device -> bring up local AP portal immediately
        startConfigAp();
    }

    setupHttpRoutes();
    server_.begin();
    httpStarted_ = true;
}

void WifiPortal::startConfigAp() {
    WiFi.mode(strlen(cfg_->wifiSsid) > 0 ? WIFI_AP_STA : WIFI_AP);
    WiFi.softAP(kApSsid);
    dns_.start(53, "*", WiFi.softAPIP());
    apRunning_ = true;
    if (state_) {
        state_->apPortalActive = true;
        strncpy(state_->ipAddr, WiFi.softAPIP().toString().c_str(), sizeof(state_->ipAddr) - 1);
    }
}

void WifiPortal::stopConfigAp() {
    if (!apRunning_) return;
    dns_.stop();
    WiFi.softAPdisconnect(true);
    apRunning_ = false;
    if (state_) state_->apPortalActive = false;
    if (strlen(cfg_->wifiSsid) > 0) {
        WiFi.mode(WIFI_STA);
        WiFi.begin(cfg_->wifiSsid, cfg_->wifiPass);
    }
}

void WifiPortal::loop() {
    if (apRunning_) dns_.processNextRequest();
    if (httpStarted_) server_.handleClient();

    bool connected = (WiFi.status() == WL_CONNECTED);
    if (state_) {
        state_->wifiConnected = connected;
        if (connected) {
            strncpy(state_->ipAddr, WiFi.localIP().toString().c_str(), sizeof(state_->ipAddr) - 1);
        } else if (apRunning_) {
            strncpy(state_->ipAddr, WiFi.softAPIP().toString().c_str(), sizeof(state_->ipAddr) - 1);
        } else {
            state_->ipAddr[0] = '\0';
        }
    }

    if (connected && !ntpConfigured_) {
        // UTC+8 China Standard Time
        configTime(8 * 3600, 0, "ntp.aliyun.com", "pool.ntp.org", "time.cloudflare.com");
        ntpConfigured_ = true;
    }

    // Reconnect periodically when STA is configured and offline (and not in OFFLINE_ONLY mode)
    if (!connected && !apRunning_ && strlen(cfg_->wifiSsid) > 0 &&
        cfg_->syncMode != SyncMode::OFFLINE_ONLY) {
        uint32_t now = millis();
        if (now - lastWifiTryMs_ > 20000) {
            lastWifiTryMs_ = now;
            WiFi.reconnect();
        }
    }
}

void WifiPortal::setupHttpRoutes() {
    server_.on("/", HTTP_GET, [this]() { handleRootPage(); });
    server_.on("/save", HTTP_POST, [this]() { handleSaveConfig(); });
    server_.on("/api/status", HTTP_GET, [this]() { handleApiStatus(); });
    server_.on("/api/sync", HTTP_POST, [this]() { handleTriggerSync(); });
    server_.on("/dl", HTTP_GET, [this]() { handleDownloadFile(); });
    server_.on("/del", HTTP_POST, [this]() { handleDeleteFile(); });
    server_.onNotFound([this]() { handleRootPage(); });
}

void WifiPortal::handleRootPage() {
    String html;
    html.reserve(6000);
    html += F("<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
              "<meta name='viewport' content='width=device-width,initial-scale=1'>"
              "<title>心力球 XinLiQiu v3.2 控制台</title><style>"
              "body{margin:0;background:#f6f7f9;color:#18181b;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;padding:16px}"
              ".wrap{max-width:620px;margin:0 auto}.card{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:18px;margin-bottom:14px}"
              "h1{font-size:18px;margin:0 0 4px}h2{font-size:14px;margin:0 0 12px;color:#3f3f46;text-transform:uppercase;letter-spacing:.04em}"
              ".sub{color:#71717a;font-size:13px;margin-bottom:14px}.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}"
              "label{display:block;font-size:12px;color:#52525b;margin:8px 0 4px}input,select{width:100%;box-sizing:border-box;padding:9px 10px;border:1px solid #d4d4d8;border-radius:8px;font-size:14px}"
              ".btn{background:#18181b;color:#fff;border:none;border-radius:8px;padding:10px 14px;font-size:14px;cursor:pointer;margin-top:12px}"
              ".btn-red{background:#dc2626}.btn-sm{padding:5px 10px;font-size:12px;margin:0 4px 0 0;text-decoration:none;display:inline-block}"
              ".row{display:flex;justify-content:space-between;align-items:center;padding:8px 0;border-bottom:1px solid #f4f4f5;font-size:13px}"
              ".badge{padding:2px 8px;border-radius:99px;font-size:11px;background:#f4f4f5;color:#3f3f46}.ok{background:#ecfdf5;color:#047857}.pend{background:#fef2f2;color:#b91c1c}"
              "</style></head><body><div class='wrap'>");

    html += F("<div class='card'><h1>心力球 XinLiQiu v3.2</h1><div class='sub'>ESP32-S3 4麦领夹录音器 / 声记 Audia 本地控制台</div>");
    html += "<div class='grid'><div>电量: <b>" + String(state_->batteryPct) + "% (" + String(state_->batteryVolt, 2) + "V)</b></div>";
    html += "<div>Audia 服务: <span class='badge " + String(state_->audiaOnline ? "ok'>在线" : "pend'>未连接") + "</span></div>";
    html += "<div>TF 存储: <b>" + String((unsigned long)state_->hw.sdFreeMB) + " / " + String((unsigned long)state_->hw.sdTotalMB) + " MB</b></div>";
    html += "<div>待同步录音: <b>" + String(state_->pendingUploads) + " 条</b></div></div>";
    html += F("<form method='post' action='/api/sync'><button class='btn'>立即同步全部录音至 Audia</button></form></div>");

    html += F("<div class='card'><h2>网络与声记 Audia 服务器配置</h2><form method='post' action='/save'>");
    html += "<label>Wi-Fi 名称 (SSID)</label><input name='ssid' value='" + String(cfg_->wifiSsid) + "'>";
    html += "<label>Wi-Fi 密码</label><input name='pass' type='password' value='" + String(cfg_->wifiPass) + "'>";
    html += "<div class='grid'><div><label>Audia 服务器 IP / 域名</label><input name='host' value='" + String(cfg_->audiaHost) + "'></div>";
    html += "<div><label>端口 (默认 8900)</label><input name='port' type='number' value='" + String(cfg_->audiaPort) + "'></div></div>";
    html += "<div class='grid'><div><label>工作模式</label><select name='smode'>"
            "<option value='0'" + String(cfg_->syncMode == SyncMode::OFFLINE_AUTO_UPLOAD ? " selected" : "") + ">离线录卡 + 自动上传 (推荐/长续航)</option>"
            "<option value='1'" + String(cfg_->syncMode == SyncMode::LIVE_STREAM_PLUS_BACKUP ? " selected" : "") + ">实时流式转写 + 本地双备份</option>"
            "<option value='2'" + String(cfg_->syncMode == SyncMode::OFFLINE_ONLY ? " selected" : "") + ">纯离线模式 (关闭 Wi-Fi)</option></select></div>";
    html += "<div><label>4麦增益 (dB, 0-37)</label><input name='gain' type='number' min='0' max='37' value='" + String(cfg_->micGainDb) + "'></div></div>";
    html += F("<button class='btn' type='submit'>保存并应用配置</button></form></div>");

    html += F("<div class='card'><h2>TF 卡录音文件</h2>");
    if (sd_ && sd_->isMounted()) {
        auto list = sd_->listRecordings();
        if (list.empty()) {
            html += F("<div class='sub'>暂无录音文件</div>");
        } else {
            for (const auto& r : list) {
                html += "<div class='row'><div><b>" + r.fileName + "</b> <span class='sub'>(" + String(r.durationSec) + "s)</span> ";
                html += "<span class='badge " + String(r.synced ? "ok'>已同步" : "pend'>待上传") + "</span></div><div>";
                html += "<a class='btn btn-sm' href='/dl?f=" + r.fileName + "'>下载</a>";
                html += "<form style='display:inline' method='post' action='/del'><input type='hidden' name='f' value='" + r.fileName + "'>";
                html += "<button class='btn btn-sm btn-red' type='submit'>删除</button></form></div></div>";
            }
        }
    } else {
        html += F("<div class='sub'>未检测到 TF 卡</div>");
    }
    html += F("</div></div></body></html>");
    server_.send(200, "text/html; charset=utf-8", html);
}

void WifiPortal::handleSaveConfig() {
    if (server_.hasArg("ssid")) strncpy(cfg_->wifiSsid, server_.arg("ssid").c_str(), sizeof(cfg_->wifiSsid) - 1);
    if (server_.hasArg("pass")) strncpy(cfg_->wifiPass, server_.arg("pass").c_str(), sizeof(cfg_->wifiPass) - 1);
    if (server_.hasArg("host")) strncpy(cfg_->audiaHost, server_.arg("host").c_str(), sizeof(cfg_->audiaHost) - 1);
    if (server_.hasArg("port")) cfg_->audiaPort = static_cast<uint16_t>(server_.arg("port").toInt());
    if (server_.hasArg("smode")) cfg_->syncMode = static_cast<SyncMode>(constrain((int)server_.arg("smode").toInt(), 0, 2));
    if (server_.hasArg("gain")) cfg_->micGainDb = static_cast<uint8_t>(constrain((int)server_.arg("gain").toInt(), 0, 37));

    NvsConfigStore::save(*cfg_);
    if (onConfigSaved_) onConfigSaved_();

    server_.sendHeader("Location", "/");
    server_.send(303);

    if (strlen(cfg_->wifiSsid) > 0) {
        WiFi.begin(cfg_->wifiSsid, cfg_->wifiPass);
    }
}

void WifiPortal::handleApiStatus() {
    JsonDocument doc;
    doc["hw"] = XINLIQIU_HW_REV;
    doc["fw"] = XINLIQIU_FW_VER;
    doc["battery_pct"] = state_->batteryPct;
    doc["battery_v"] = state_->batteryVolt;
    doc["recording"] = state_->isRecording;
    doc["audia_online"] = state_->audiaOnline;
    doc["pending_uploads"] = state_->pendingUploads;
    doc["es7210_ok"] = state_->hw.es7210Ok;
    doc["cst816d_ok"] = state_->hw.cst816dOk;
    doc["qmi8658a_ok"] = state_->hw.qmi8658aOk;
    doc["sd_ok"] = state_->hw.sdOk;
    String out;
    serializeJson(doc, out);
    server_.send(200, "application/json", out);
}

void WifiPortal::handleDownloadFile() {
    if (!sd_ || !sd_->isMounted() || !server_.hasArg("f")) {
        server_.send(400, "text/plain", "Bad request");
        return;
    }
    String fn = server_.arg("f");
    if (fn.indexOf("..") >= 0 || fn.indexOf('/') >= 0) {
        server_.send(400, "text/plain", "Invalid filename");
        return;
    }
    File f = SD.open("/rec/" + fn, FILE_READ);
    if (!f) {
        server_.send(404, "text/plain", "Not found");
        return;
    }
    server_.sendHeader("Content-Disposition", "attachment; filename=\"" + fn + "\"");
    server_.streamFile(f, "audio/wav");
    f.close();
}

void WifiPortal::handleDeleteFile() {
    if (sd_ && server_.hasArg("f")) {
        sd_->deleteRecording(server_.arg("f"));
        if (state_) state_->pendingUploads = sd_->countPendingUploads();
    }
    server_.sendHeader("Location", "/");
    server_.send(303);
}

void WifiPortal::handleTriggerSync() {
    if (onSyncReq_) onSyncReq_();
    server_.sendHeader("Location", "/");
    server_.send(303);
}

}  // namespace xlq::net
