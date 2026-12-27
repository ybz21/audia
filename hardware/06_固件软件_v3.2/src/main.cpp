/**
 * 心力球 XinLiQiu v3.2 — Main Firmware Entrypoint
 * Hardware: ESP32-S3-WROOM-1-N16R8 | ES7210 4-Mic | GC9A01+CST816D | QMI8658A | TF-01A | SW1
 * Backend:  声记 Audia (https://<LAN_IP>:8900)
 */

#include <Arduino.h>
#include <ArduinoJson.h>
#include <Wire.h>
#include <WiFi.h>
#include <time.h>

#include "board_pins_v3_2.h"
#include "app_config.h"
#include "drivers/es7210.h"
#include "drivers/gc9a01_display.h"
#include "drivers/cst816d_touch.h"
#include "drivers/qmi8658a_imu.h"
#include "drivers/power_button.h"
#include "audio/audio_pipeline.h"
#include "storage/sd_recorder.h"
#include "net/audia_client.h"
#include "net/wifi_portal.h"
#include "net/ble_companion.h"
#include "ui/ui_manager.h"

using namespace xlq;

namespace {

DeviceConfig gCfg;
RuntimeState gState;

drivers::Es7210        gEs7210(Wire, pins::ADDR_ES7210);
drivers::Gc9a01Display gDisplay;
drivers::Cst816dTouch  gTouch(Wire, pins::TP_RST, pins::TP_INT, pins::ADDR_CST816D);
drivers::Qmi8658aImu   gImu(Wire);
drivers::PowerButton   gPower;

audio::AudioPipeline   gAudio;
storage::SdRecorder    gSd;
net::AudiaLiveWs       gLiveWs;
net::WifiPortal        gWifi;
net::BleCompanion      gBle;
ui::UiManager          gUi;

uint32_t gRecStartMs        = 0;
uint32_t gLastActivityMs    = 0;
bool     gScreenDimmed      = false;
bool     gScreenOff         = false;
volatile bool gSyncNowFlag  = false;
volatile bool gStartRecFlag = false;
volatile bool gStopRecFlag  = false;

void wakeScreen() {
    gLastActivityMs = millis();
    if (gScreenOff) {
        gDisplay.sleep(false);
        gScreenOff = false;
    }
    if (gScreenDimmed) {
        gDisplay.setBrightness(gCfg.brightnessPct);
        gScreenDimmed = false;
    }
}

void startRecordingNow() {
    if (gState.isRecording) return;
    wakeScreen();

    String fname;
    bool sdStarted = gSd.isMounted() ? gSd.startRecording(fname) : false;
    bool wantWs = (gCfg.syncMode == SyncMode::LIVE_STREAM_PLUS_BACKUP) && gState.wifiConnected;
    bool wsStarted = false;

    if (wantWs) {
        struct tm tmNow;
        char title[48], dateStr[16] = "";
        if (getLocalTime(&tmNow, 0) && tmNow.tm_year >= 124) {
            snprintf(dateStr, sizeof(dateStr), "%04d-%02d-%02d", tmNow.tm_year + 1900, tmNow.tm_mon + 1, tmNow.tm_mday);
            snprintf(title, sizeof(title), "XinLiQiu %04d-%02d-%02d %02d:%02d:%02d",
                     tmNow.tm_year + 1900, tmNow.tm_mon + 1, tmNow.tm_mday,
                     tmNow.tm_hour, tmNow.tm_min, tmNow.tm_sec);
        } else {
            snprintf(title, sizeof(title), "XinLiQiu %s", fname.c_str());
        }
        wsStarted = gLiveWs.connect(gCfg, title, dateStr);
    }

    if (!sdStarted && !wsStarted) {
        Serial.println("[REC] Failed: neither TF card nor Audia live stream available!");
        return;
    }

    strncpy(gState.recFileName, fname.c_str(), sizeof(gState.recFileName) - 1);
    gState.recElapsedSec = 0;
    gState.recBookmarkCount = 0;
    gState.liveSpeaker[0] = '\0';
    gState.liveText[0] = '\0';
    gState.wsStreaming = wsStarted;
    gState.isRecording = true;
    gRecStartMs = millis();

    gAudio.setRecording(true, wsStarted);
    gUi.setScreen(ui::ScreenId::RECORDING);
    Serial.printf("[REC] Started -> file=%s live_ws=%d\n", fname.c_str(), wsStarted ? 1 : 0);
}

void stopRecordingNow() {
    if (!gState.isRecording) return;
    gAudio.setRecording(false, false);

    // Drain any remaining audio in PSRAM ring buffer before closing WAV
    uint8_t drainBuf[4096];
    while (gAudio.availableSdPcm() > 0) {
        size_t n = gAudio.readSdPcm(drainBuf, sizeof(drainBuf));
        if (n > 0) gSd.writePcmBytes(drainBuf, n);
    }
    if (gLiveWs.isConnected()) {
        while (gAudio.availableWsPcm() > 0) {
            size_t n = gAudio.readWsPcm(drainBuf, min((size_t)1600, sizeof(drainBuf)));
            if (n > 0) gLiveWs.sendPcmFrame(drainBuf, n);
        }
        gLiveWs.disconnect();
    }

    String completedPath;
    gSd.stopRecording(completedPath);
    gState.isRecording = false;
    gState.wsStreaming = false;
    gSd.refreshSpace(gState.hw.sdTotalMB, gState.hw.sdFreeMB);

    // If live WebSocket succeeded end-to-end, mark local backup as already synced to avoid duplicates
    if (!completedPath.isEmpty() && gCfg.syncMode == SyncMode::LIVE_STREAM_PLUS_BACKUP && gState.audiaOnline) {
        gSd.markSynced(gState.recFileName);
    }
    gState.pendingUploads = gSd.countPendingUploads();
    gUi.setScreen(ui::ScreenId::HOME);
    Serial.printf("[REC] Stopped -> %s (pending=%u)\n", completedPath.c_str(), gState.pendingUploads);

    if (gCfg.syncMode == SyncMode::OFFLINE_AUTO_UPLOAD && gState.pendingUploads > 0) {
        gSyncNowFlag = true;
    }
}

void toggleRecording() {
    if (gState.isRecording) stopRecordingNow();
    else startRecordingNow();
}

void enterLowPowerSleep() {
    if (gState.isRecording) stopRecordingNow();
    Serial.println("[PWR] Entering Deep Sleep (press SW1 to wake)...");
    gDisplay.sleep(true);
    gTouch.sleep();
    gEs7210.enterSleep();
    WiFi.disconnect(true);
    WiFi.mode(WIFI_OFF);
    gPower.enterDeepSleep();
}

// Background Network & Audia Sync Task (Core 0, low priority — never blocks audio or UI!)
void syncTaskEntry(void*) {
    uint32_t lastHealthMs = 0;
    uint32_t lastAutoSyncMs = 0;

    while (true) {
        uint32_t now = millis();

        // 1. Periodic Audia /api/health probe every 15 seconds when Wi-Fi connected
        if (gState.wifiConnected && !gState.isRecording && !gState.isUploading &&
            (now - lastHealthMs > 15000 || lastHealthMs == 0)) {
            lastHealthMs = now;
            gState.audiaOnline = net::AudiaClient::checkHealth(gCfg);
        } else if (!gState.wifiConnected) {
            gState.audiaOnline = false;
        }

        // 2. Drain pending TF recordings to Audia POST /api/recordings/upload
        bool shouldSync = gSyncNowFlag ||
                          (gCfg.syncMode == SyncMode::OFFLINE_AUTO_UPLOAD &&
                           (now - lastAutoSyncMs > 30000));
        if (shouldSync && gState.wifiConnected && gState.audiaOnline && !gState.isRecording && gSd.isMounted()) {
            gSyncNowFlag = false;
            lastAutoSyncMs = now;
            storage::RecordingEntry entry;
            while (!gState.isRecording && gSd.getNextPending(entry)) {
                gState.isUploading = true;
                gState.uploadProgressPct = 0;
                strncpy(gState.uploadingFile, entry.fileName.c_str(), sizeof(gState.uploadingFile) - 1);

                String title = "XinLiQiu " + entry.fileName;
                title.replace(".wav", "");
                Serial.printf("[SYNC] Uploading %s (%u bytes) to Audia...\n", entry.fileName.c_str(), entry.sizeBytes);

                bool ok = net::AudiaClient::uploadWavFile(
                    gCfg, entry.fullPath, title, entry.recordedDate,
                    [](uint8_t pct) { gState.uploadProgressPct = pct; });

                gState.isUploading = false;
                if (ok) {
                    gSd.markSynced(entry.fileName);
                    gState.pendingUploads = gSd.countPendingUploads();
                    Serial.printf("[SYNC] Success -> %s\n", entry.fileName.c_str());
                } else {
                    Serial.printf("[SYNC] Upload failed -> %s (will retry)\n", entry.fileName.c_str());
                    break;
                }
            }
        }
        vTaskDelay(pdMS_TO_TICKS(500));
    }
}

void handleSerialCli() {
    if (!Serial.available()) return;
    String line = Serial.readStringUntil('\n');
    line.trim();
    if (line.isEmpty()) return;

    if (line == "help") {
        Serial.println("Commands: status | selftest | rec | stop | sync | wifi <ssid> <pass> | server <host> <port> | sleep");
    } else if (line == "status") {
        Serial.printf("XinLiQiu %s FW %s | VBAT=%.2fV (%u%%) | ES7210=%d TP=%d IMU=%d(0x%02X) SD=%d(%lluMB free) | WiFi=%d(%s) Audia=%d Pending=%u\n",
                      XINLIQIU_HW_REV, XINLIQIU_FW_VER, gState.batteryVolt, gState.batteryPct,
                      gState.hw.es7210Ok, gState.hw.cst816dOk, gState.hw.qmi8658aOk, gState.hw.qmiAddr,
                      gState.hw.sdOk, (unsigned long long)gState.hw.sdFreeMB,
                      gState.wifiConnected, gState.ipAddr, gState.audiaOnline, gState.pendingUploads);
        Serial.printf("  4-Mic RMS (dBFS): MK1=%.1f MK2=%.1f MK3=%.1f MK4=%.1f\n",
                      gState.micRmsDb[0], gState.micRmsDb[1], gState.micRmsDb[2], gState.micRmsDb[3]);
    } else if (line == "selftest") {
        wakeScreen();
        gUi.setScreen(ui::ScreenId::SELFTEST);
    } else if (line == "rec") {
        startRecordingNow();
    } else if (line == "stop") {
        stopRecordingNow();
    } else if (line == "sync") {
        gSyncNowFlag = true;
    } else if (line == "sleep") {
        enterLowPowerSleep();
    } else if (line.startsWith("wifi ")) {
        int sp = line.indexOf(' ', 5);
        if (sp > 5) {
            String s = line.substring(5, sp);
            String p = line.substring(sp + 1);
            strncpy(gCfg.wifiSsid, s.c_str(), sizeof(gCfg.wifiSsid) - 1);
            strncpy(gCfg.wifiPass, p.c_str(), sizeof(gCfg.wifiPass) - 1);
            NvsConfigStore::save(gCfg);
            WiFi.begin(gCfg.wifiSsid, gCfg.wifiPass);
            Serial.printf("[CLI] Wi-Fi saved -> %s\n", gCfg.wifiSsid);
        }
    } else if (line.startsWith("server ")) {
        int sp = line.indexOf(' ', 7);
        String h = (sp > 7) ? line.substring(7, sp) : line.substring(7);
        uint16_t port = (sp > 7) ? static_cast<uint16_t>(line.substring(sp + 1).toInt()) : 8900;
        strncpy(gCfg.audiaHost, h.c_str(), sizeof(gCfg.audiaHost) - 1);
        gCfg.audiaPort = port;
        NvsConfigStore::save(gCfg);
        Serial.printf("[CLI] Audia server saved -> https://%s:%u\n", gCfg.audiaHost, gCfg.audiaPort);
    }
}

}  // namespace

void setup() {
    Serial.begin(115200);
    delay(250);
    Serial.printf("\n=== XinLiQiu %s Firmware %s Booting ===\n", XINLIQIU_HW_REV, XINLIQIU_FW_VER);

    NvsConfigStore::load(gCfg);
    gPower.begin();
    gPower.sampleBattery(gState.batteryVolt, gState.batteryPct, gState.isCharging);

    // 1. Shared I2C Bus (GPIO8 SDA / GPIO9 SCL @ 400 kHz)
    Wire.begin(pins::I2C_SDA, pins::I2C_SCL, pins::I2C_FREQ);

    // 2. Display (GC9A01 240x240 SPI DMA + PSRAM framebuffer)
    gDisplay.begin();
    gDisplay.setBrightness(gCfg.brightnessPct);

    // 3. Hardware Drivers Bring-up
    gState.hw.cst816dOk  = gTouch.begin();
    gState.hw.qmi8658aOk = gImu.begin();
    gState.hw.qmiAddr    = gImu.address();
    gState.hw.es7210Ok   = gEs7210.begin(audio::AudioPipeline::SAMPLE_RATE, gCfg.micGainDb);
    gState.hw.sdOk       = gSd.begin(gState.hw.sdTotalMB, gState.hw.sdFreeMB);
    gState.pendingUploads = gSd.countPendingUploads();

    Serial.printf("[BOOT] ES7210=%d CST816D=%d QMI8658A=%d(0x%02X) SD=%d(%lluMB free)\n",
                  gState.hw.es7210Ok, gState.hw.cst816dOk, gState.hw.qmi8658aOk, gState.hw.qmiAddr,
                  gState.hw.sdOk, (unsigned long long)gState.hw.sdFreeMB);

    // 4. Start 4-Mic TDM Audio Capture Pipeline on Core 1
    gAudio.begin(&gState, &gCfg);

    // 5. Network, Web Console & BLE Companion
    gWifi.setOnConfigSaved([]() {
        gEs7210.setMicGainDb(gCfg.micGainDb);
        gAudio.setBeamformMode(gCfg.bfMode);
    });
    gWifi.setOnSyncRequested([]() { gSyncNowFlag = true; });
    gWifi.begin(&gCfg, &gState, &gSd);

    gBle.begin(&gCfg, &gState, [](const String& cmd) {
        if (cmd == "START_REC") gStartRecFlag = true;
        else if (cmd == "STOP_REC") gStopRecFlag = true;
        else if (cmd == "SYNC_NOW") gSyncNowFlag = true;
        else if (cmd.startsWith("{")) {
            JsonDocument doc;
            if (deserializeJson(doc, cmd) == DeserializationError::Ok) {
                if (doc["ssid"].is<const char*>()) strncpy(gCfg.wifiSsid, doc["ssid"], sizeof(gCfg.wifiSsid) - 1);
                if (doc["pass"].is<const char*>()) strncpy(gCfg.wifiPass, doc["pass"], sizeof(gCfg.wifiPass) - 1);
                if (doc["host"].is<const char*>()) strncpy(gCfg.audiaHost, doc["host"], sizeof(gCfg.audiaHost) - 1);
                if (doc["port"].is<uint16_t>())    gCfg.audiaPort = doc["port"];
                NvsConfigStore::save(gCfg);
                if (strlen(gCfg.wifiSsid) > 0) WiFi.begin(gCfg.wifiSsid, gCfg.wifiPass);
            }
        }
    });

    // 6. Circular UI Manager
    ui::UiCallbacks cbs;
    cbs.onToggleRecord    = []() { toggleRecording(); };
    cbs.onSyncNow         = []() { gSyncNowFlag = true; };
    cbs.onCycleSyncMode   = []() {
        uint8_t next = (static_cast<uint8_t>(gCfg.syncMode) + 1) % 3;
        gCfg.syncMode = static_cast<SyncMode>(next);
        NvsConfigStore::save(gCfg);
    };
    cbs.onToggleApPortal  = []() {
        if (gState.apPortalActive) gWifi.stopConfigAp();
        else gWifi.startConfigAp();
    };
    cbs.onCycleBrightness = []() {
        gCfg.brightnessPct = (gCfg.brightnessPct < 50) ? 75 : ((gCfg.brightnessPct < 90) ? 100 : 35);
        gDisplay.setBrightness(gCfg.brightnessPct);
        NvsConfigStore::save(gCfg);
    };
    cbs.onEnterSleep      = []() { enterLowPowerSleep(); };
    gUi.begin(&gDisplay, &gCfg, &gState, cbs);

    // If holding SW1 during power-on, jump straight into Hardware Solder Self-Test!
    if (digitalRead(pins::BTN_PWR) == LOW) {
        gUi.setScreen(ui::ScreenId::SELFTEST);
    }

    // 7. Launch Background Audia Sync Task on Core 0
    xTaskCreatePinnedToCore(syncTaskEntry, "xlq_sync", 8192, nullptr, 1, nullptr, 0);
    gLastActivityMs = millis();
}

void loop() {
    uint32_t now = millis();

    // Deferred BLE remote triggers (executed cleanly on main loop thread)
    if (gStartRecFlag) { gStartRecFlag = false; startRecordingNow(); }
    if (gStopRecFlag)  { gStopRecFlag = false;  stopRecordingNow(); }

    // 1. Drain PSRAM Audio Ring Buffers -> SD Card & Live Audia WebSocket
    if (gState.isRecording) {
        gState.recElapsedSec = (now - gRecStartMs) / 1000;
        static uint8_t ioBuf[4096];
        size_t nSd = gAudio.readSdPcm(ioBuf, sizeof(ioBuf));
        if (nSd > 0) gSd.writePcmBytes(ioBuf, nSd);
        gSd.periodicFlushIfDue();

        if (gLiveWs.isConnected()) {
            // Send 50ms PCM frames (1600 bytes @ 16kHz 16-bit mono)
            while (gAudio.availableWsPcm() >= 1600) {
                size_t nWs = gAudio.readWsPcm(ioBuf, 1600);
                if (!gLiveWs.sendPcmFrame(ioBuf, nWs)) {
                    gState.wsStreaming = false;
                    break;
                }
            }
            gLiveWs.pollIncoming([](const char* spk, const char* txt) {
                strncpy(gState.liveSpeaker, spk, sizeof(gState.liveSpeaker) - 1);
                strncpy(gState.liveText, txt, sizeof(gState.liveText) - 1);
            });
        }
    }

    // 2. Touch Input
    drivers::TouchEvent tev;
    if (gTouch.poll(tev)) {
        if (gScreenOff) {
            wakeScreen();
        } else {
            wakeScreen();
            gUi.handleTouch(tev);
        }
    }

    // 3. Side Button SW1 (GPIO2)
    auto btnAct = gPower.pollButton();
    if (btnAct != drivers::ButtonAction::NONE) {
        gState.btnPressCount++;
        if (btnAct == drivers::ButtonAction::SHORT_PRESS) {
            if (gState.isRecording) {
                gState.recBookmarkCount++;
                gSd.addBookmark(gState.recElapsedSec);
                wakeScreen();
            } else if (gScreenOff) {
                wakeScreen();
            } else {
                gDisplay.sleep(true);
                gScreenOff = true;
            }
        } else if (btnAct == drivers::ButtonAction::DOUBLE_PRESS ||
                   btnAct == drivers::ButtonAction::LONG_PRESS) {
            toggleRecording();
        } else if (btnAct == drivers::ButtonAction::SUPER_LONG_HOLD) {
            enterLowPowerSleep();
        }
    }

    // 4. IMU 6-Axis Poll (50 Hz) -> Raise-to-Wake, Face-Down Sleep, Double-Tap Quick Record
    static uint32_t lastImuMs = 0;
    if (now - lastImuMs >= 20) {
        lastImuMs = now;
        drivers::ImuSample imu;
        if (gImu.update(imu)) {
            gState.imuAx = imu.ax; gState.imuAy = imu.ay; gState.imuAz = imu.az;
            gState.imuPitchDeg = imu.pitchDeg;
            gState.imuRollDeg  = imu.rollDeg;
            if (gCfg.raiseToWake && imu.raiseToWakeTriggered && gScreenOff) {
                wakeScreen();
            }
            if (gCfg.doubleTapRecord && imu.doubleTapTriggered && gUi.currentScreen() != ui::ScreenId::SELFTEST) {
                toggleRecording();
            }
            if (imu.faceDown && !gScreenOff && gUi.currentScreen() != ui::ScreenId::SELFTEST &&
                (now - gLastActivityMs > 3000)) {
                gDisplay.sleep(true);
                gScreenOff = true;
            }
        }
    }

    // 5. Battery Monitor (every 2s) + Low-Battery Protection
    static uint32_t lastBatMs = 0;
    if (now - lastBatMs >= 2000) {
        lastBatMs = now;
        gPower.sampleBattery(gState.batteryVolt, gState.batteryPct, gState.isCharging);
        if (gState.batteryVolt > 2.5f && gState.batteryVolt < 3.36f && !gState.isCharging) {
            Serial.println("[PWR] Critical low battery (<3.36V) -> safe save & shutdown!");
            enterLowPowerSleep();
        }
    }

    // 6. Auto-Dim & Auto-Screen-Off Power Saver (never turns off during Self-Test)
    if (!gScreenOff && gUi.currentScreen() != ui::ScreenId::SELFTEST) {
        uint32_t idleSec = (now - gLastActivityMs) / 1000;
        if (!gScreenDimmed && idleSec >= gCfg.screenDimSec) {
            gDisplay.setBrightness(15);
            gScreenDimmed = true;
        }
        if (idleSec >= gCfg.screenOffSec) {
            gDisplay.sleep(true);
            gScreenOff = true;
        }
    }

    // 7. Render Circular UI, Service Web Portal, BLE & USB-CDC Serial CLI
    if (!gScreenOff) {
        gUi.render();
    }
    gWifi.loop();
    gBle.updateTelemetry();
    handleSerialCli();

    delay(5);
}
