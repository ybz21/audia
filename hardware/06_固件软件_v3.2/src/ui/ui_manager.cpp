#include "ui_manager.h"
#include <Arduino.h>
#include <math.h>
#include <stdio.h>
#include <time.h>

namespace xlq::ui {

using namespace xlq::drivers;

void UiManager::begin(Gc9a01Display* disp, DeviceConfig* cfg, RuntimeState* state, UiCallbacks cbs) {
    disp_ = disp;
    cfg_ = cfg;
    state_ = state;
    cbs_ = cbs;
    screen_ = ScreenId::HOME;
}

void UiManager::setScreen(ScreenId id) {
    screen_ = id;
    lastRenderMs_ = 0;
}

void UiManager::handleTouch(const TouchEvent& ev) {
    if (!ev.valid) return;
    if (state_) {
        state_->lastTouchX = ev.x;
        state_->lastTouchY = ev.y;
    }

    // Swipe navigation across non-recording screens (or swipe right from SelfTest to exit)
    if (ev.gesture == TouchGesture::SWIPE_LEFT) {
        if (screen_ == ScreenId::HOME) screen_ = ScreenId::SYNC;
        else if (screen_ == ScreenId::SYNC) screen_ = ScreenId::SETTINGS;
        return;
    }
    if (ev.gesture == TouchGesture::SWIPE_RIGHT) {
        if (screen_ == ScreenId::SELFTEST) screen_ = ScreenId::SETTINGS;
        else if (screen_ == ScreenId::SETTINGS) screen_ = ScreenId::SYNC;
        else if (screen_ == ScreenId::SYNC) screen_ = ScreenId::HOME;
        return;
    }

    // Double-tap anywhere on Home/Recording toggles recording cleanly
    if (ev.gesture == TouchGesture::DOUBLE_TAP) {
        if ((screen_ == ScreenId::HOME || screen_ == ScreenId::RECORDING) && cbs_.onToggleRecord) {
            cbs_.onToggleRecord();
        }
        return;
    }

    // Single tap hit-testing
    if (ev.gesture == TouchGesture::SINGLE_TAP || (ev.gesture == TouchGesture::NONE && ev.points > 0)) {
        int dx = ev.x - 120;
        int dy = ev.y - 120;
        int dist2 = dx * dx + dy * dy;

        if (screen_ == ScreenId::HOME) {
            // Center Record Button (r <= 48)
            if (dist2 <= 48 * 48 && cbs_.onToggleRecord) {
                cbs_.onToggleRecord();
            } else if (ev.y > 176) {
                screen_ = ScreenId::SYNC;
            }
        } else if (screen_ == ScreenId::RECORDING) {
            // Tap lower center Stop button (cx=120, cy=182, r=28)
            int sdx = ev.x - 120, sdy = ev.y - 182;
            if ((sdx * sdx + sdy * sdy <= 30 * 30) && cbs_.onToggleRecord) {
                cbs_.onToggleRecord();
            }
        } else if (screen_ == ScreenId::SYNC) {
            // Tap "SYNC NOW" pill (y in 156..196)
            if (ev.y >= 152 && ev.y <= 198 && cbs_.onSyncNow) {
                cbs_.onSyncNow();
            }
        } else if (screen_ == ScreenId::SETTINGS) {
            if (ev.y >= 54 && ev.y < 90 && cbs_.onCycleSyncMode) cbs_.onCycleSyncMode();
            else if (ev.y >= 90 && ev.y < 126 && cbs_.onToggleApPortal) cbs_.onToggleApPortal();
            else if (ev.y >= 126 && ev.y < 162 && cbs_.onCycleBrightness) cbs_.onCycleBrightness();
            else if (ev.y >= 162 && ev.y < 206) {
                if (ev.x < 126) screen_ = ScreenId::SELFTEST;
                else if (cbs_.onEnterSleep) cbs_.onEnterSleep();
            }
        } else if (screen_ == ScreenId::SELFTEST) {
            // Tap bottom EXIT pill
            if (ev.y >= 198) screen_ = ScreenId::SETTINGS;
        }
    }
}

void UiManager::drawOuterBatteryArc() {
    // Subtle dark track around outer edge (r = 114..119)
    disp_->drawArcRing(120, 120, 115, 119, 0.0f, 360.0f, color::CARD_DARK);
    uint16_t arcColor = color::OK_GREEN;
    if (state_->batteryPct <= 15) arcColor = color::REC_RED;
    else if (state_->batteryPct <= 35) arcColor = color::WARN_AMBER;
    float deg = (360.0f * state_->batteryPct) / 100.0f;
    disp_->drawArcRing(120, 120, 115, 119, 0.0f, deg, arcColor);
}

void UiManager::drawPageDots(uint8_t activeIdx, uint8_t total) {
    int startX = 120 - ((total - 1) * 12) / 2;
    for (uint8_t i = 0; i < total; ++i) {
        disp_->fillCircle(startX + i * 12, 222, (i == activeIdx) ? 3 : 2,
                          (i == activeIdx) ? color::TEXT_WHITE : color::BORDER_DARK);
    }
}

void UiManager::render() {
    if (!disp_ || !state_) return;
    uint32_t now = millis();
    uint32_t interval = (screen_ == ScreenId::RECORDING || screen_ == ScreenId::SELFTEST) ? 50 : 200;
    if (now - lastRenderMs_ < interval) return;
    lastRenderMs_ = now;

    // Auto-switch to RECORDING screen while active
    if (state_->isRecording && screen_ != ScreenId::RECORDING && screen_ != ScreenId::SELFTEST) {
        screen_ = ScreenId::RECORDING;
    } else if (!state_->isRecording && screen_ == ScreenId::RECORDING) {
        screen_ = ScreenId::HOME;
    }

    disp_->clear(color::BG_DARK);
    switch (screen_) {
        case ScreenId::HOME:      renderHome(); break;
        case ScreenId::RECORDING: renderRecording(); break;
        case ScreenId::SYNC:      renderSync(); break;
        case ScreenId::SETTINGS:  renderSettings(); break;
        case ScreenId::SELFTEST:  renderSelfTest(); break;
    }
    disp_->flush();
}

void UiManager::renderHome() {
    drawOuterBatteryArc();

    // Top status strip: Audia Online dot + Battery % + SD state
    uint16_t dotCol = state_->audiaOnline ? color::OK_GREEN :
                      (state_->apPortalActive ? color::WARN_AMBER : color::TEXT_DIM);
    disp_->fillCircle(72, 32, 4, dotCol);
    const char* netLbl = state_->audiaOnline ? "AUDIA" :
                         (state_->apPortalActive ? "AP" :
                         (state_->wifiConnected ? "WIFI" : "LOCAL"));
    disp_->drawText(81, 29, netLbl, color::TEXT_MUTED, 1);

    char batBuf[12];
    snprintf(batBuf, sizeof(batBuf), "%u%%%s", state_->batteryPct, state_->isCharging ? "+" : "");
    disp_->drawText(138, 29, batBuf, color::TEXT_MUTED, 1);

    // Clock or title
    struct tm tmNow;
    char timeStr[16];
    if (getLocalTime(&tmNow, 0) && tmNow.tm_year >= 124) {
        snprintf(timeStr, sizeof(timeStr), "%02d:%02d", tmNow.tm_hour, tmNow.tm_min);
    } else {
        snprintf(timeStr, sizeof(timeStr), "XLQ 3.2");
    }
    disp_->drawTextCentered(120, 48, timeStr, color::TEXT_WHITE, 2);

    // Center Tactile One-Tap Record Ring
    disp_->fillCircle(120, 124, 44, color::CARD_DARK);
    disp_->drawCircle(120, 124, 44, color::BORDER_DARK);
    disp_->drawCircle(120, 124, 43, color::BORDER_DARK);
    disp_->fillCircle(120, 124, 24, color::REC_RED);
    disp_->drawTextCentered(120, 178, "TAP TO RECORD", color::TEXT_MUTED, 1);

    // Pending sync hint pill
    char footBuf[32];
    if (state_->isUploading) {
        snprintf(footBuf, sizeof(footBuf), "SYNC %u%%", state_->uploadProgressPct);
        disp_->drawTextCentered(120, 196, footBuf, color::SYNC_BLUE, 1);
    } else if (state_->pendingUploads > 0) {
        snprintf(footBuf, sizeof(footBuf), "%u PENDING SYNC", state_->pendingUploads);
        disp_->drawTextCentered(120, 196, footBuf, color::WARN_AMBER, 1);
    } else if (!state_->hw.sdOk) {
        disp_->drawTextCentered(120, 196, "NO TF CARD", color::REC_RED, 1);
    } else {
        disp_->drawTextCentered(120, 196, "READY", color::OK_GREEN, 1);
    }

    drawPageDots(0, 3);
}

void UiManager::renderRecording() {
    // Pulsing perimeter recording arc
    float phase = fmodf(millis() / 16.0f, 360.0f);
    disp_->drawArcRing(120, 120, 114, 119, 0.0f, 360.0f, color::REC_RED_DIM);
    disp_->drawArcRing(120, 120, 114, 119, phase, phase + 110.0f, color::REC_RED);

    // Top REC pill + Live/SD badge
    bool blink = ((millis() / 500) % 2) == 0;
    if (blink) disp_->fillCircle(76, 34, 4, color::REC_RED);
    const char* modeTag = state_->wsStreaming ? "LIVE+SD" : "SD REC";
    disp_->drawText(86, 31, modeTag, color::TEXT_WHITE, 1);

    // Large MM:SS Timer
    uint32_t m = state_->recElapsedSec / 60;
    uint32_t s = state_->recElapsedSec % 60;
    char tBuf[16];
    snprintf(tBuf, sizeof(tBuf), "%02lu:%02lu", static_cast<unsigned long>(m), static_cast<unsigned long>(s));
    disp_->drawTextCentered(120, 52, tBuf, color::TEXT_WHITE, 3);

    // 32-Bar Real-Time Symmetric Audio Waveform (x = 24..216, center y = 118)
    for (int i = 0; i < 32; ++i) {
        uint8_t idx = (state_->waveformHead + i) % 32;
        float lvl = state_->waveformHist[idx];
        int halfH = max(2, static_cast<int>(lvl * 28.0f));
        int bx = 24 + i * 6;
        uint16_t barCol = (lvl > 0.65f) ? color::REC_RED : color::TEXT_WHITE;
        disp_->fillRect(bx, 118 - halfH, 4, halfH * 2, barCol);
    }

    // Live Audia speaker tag or bookmark count
    if (state_->wsStreaming && strlen(state_->liveSpeaker) > 0) {
        disp_->drawTextCentered(120, 154, state_->liveSpeaker, color::OK_GREEN, 1);
    } else if (state_->recBookmarkCount > 0) {
        char bm[24];
        snprintf(bm, sizeof(bm), "MARKS: %lu", static_cast<unsigned long>(state_->recBookmarkCount));
        disp_->drawTextCentered(120, 154, bm, color::WARN_AMBER, 1);
    } else {
        disp_->drawTextCentered(120, 154, "4-MIC ARRAY ACTIVE", color::TEXT_MUTED, 1);
    }

    // Tactile Stop Button (rounded square inside circle)
    disp_->fillCircle(120, 190, 22, color::CARD_DARK);
    disp_->drawCircle(120, 190, 22, color::REC_RED);
    disp_->fillRoundRect(111, 181, 18, 18, 3, color::REC_RED);
}

void UiManager::renderSync() {
    // Outer ring shows active upload % (or full emerald when synced)
    disp_->drawArcRing(120, 120, 115, 119, 0.0f, 360.0f, color::CARD_DARK);
    if (state_->isUploading) {
        disp_->drawArcRing(120, 120, 115, 119, 0.0f, 3.6f * state_->uploadProgressPct, color::SYNC_BLUE);
    } else if (state_->pendingUploads == 0) {
        disp_->drawArcRing(120, 120, 115, 119, 0.0f, 360.0f, color::OK_GREEN);
    }

    disp_->drawTextCentered(120, 32, "AUDIA SYNC", color::TEXT_MUTED, 1);

    char cntBuf[16];
    if (state_->isUploading) {
        snprintf(cntBuf, sizeof(cntBuf), "%u%%", state_->uploadProgressPct);
        disp_->drawTextCentered(120, 58, cntBuf, color::SYNC_BLUE, 3);
        disp_->drawTextCentered(120, 92, "UPLOADING WAV...", color::TEXT_WHITE, 1);
    } else {
        snprintf(cntBuf, sizeof(cntBuf), "%u", state_->pendingUploads);
        disp_->drawTextCentered(120, 58, cntBuf, state_->pendingUploads ? color::WARN_AMBER : color::OK_GREEN, 3);
        disp_->drawTextCentered(120, 92, state_->pendingUploads ? "FILES PENDING" : "ALL SYNCED", color::TEXT_WHITE, 1);
    }

    char infoBuf[36];
    snprintf(infoBuf, sizeof(infoBuf), "TF FREE: %llu MB", (unsigned long long)state_->hw.sdFreeMB);
    disp_->drawTextCentered(120, 114, infoBuf, color::TEXT_MUTED, 1);

    snprintf(infoBuf, sizeof(infoBuf), "HOST: %s", cfg_->audiaHost);
    disp_->drawTextCentered(120, 130, infoBuf, color::TEXT_DIM, 1);

    // Sync Now Pill Button
    uint16_t btnFill = (state_->audiaOnline && !state_->isUploading) ? color::TEXT_WHITE : color::CARD_DARK;
    uint16_t btnTxt  = (state_->audiaOnline && !state_->isUploading) ? color::BG_DARK : color::TEXT_MUTED;
    disp_->fillRoundRect(56, 158, 128, 34, 17, btnFill);
    disp_->drawTextCentered(120, 171, state_->isUploading ? "SYNCING..." : "SYNC NOW", btnTxt, 1);

    drawPageDots(1, 3);
}

void UiManager::renderSettings() {
    drawOuterBatteryArc();
    disp_->drawTextCentered(120, 30, "SETTINGS", color::TEXT_MUTED, 1);

    auto drawRow = [&](int y, const char* lbl, const char* val, uint16_t valCol) {
        disp_->fillRoundRect(34, y, 172, 30, 8, color::CARD_DARK);
        disp_->drawRoundRect(34, y, 172, 30, 8, color::BORDER_DARK);
        disp_->drawText(44, y + 11, lbl, color::TEXT_MUTED, 1);
        disp_->drawText(124, y + 11, val, valCol, 1);
    };

    const char* modeVal = (cfg_->syncMode == SyncMode::OFFLINE_AUTO_UPLOAD) ? "OFF+SYNC" :
                          (cfg_->syncMode == SyncMode::LIVE_STREAM_PLUS_BACKUP) ? "LIVE WS" : "OFFLINE";
    drawRow(54, "MODE", modeVal, color::TEXT_WHITE);

    const char* apVal = state_->apPortalActive ? "192.168.4.1" :
                        (state_->wifiConnected ? state_->ipAddr : "START AP");
    drawRow(90, "WEB", apVal, state_->apPortalActive ? color::WARN_AMBER : color::OK_GREEN);

    char briVal[12];
    snprintf(briVal, sizeof(briVal), "%u%%", cfg_->brightnessPct);
    drawRow(126, "BRIGHT", briVal, color::TEXT_WHITE);

    // Bottom split buttons: HW TEST | SLEEP
    disp_->fillRoundRect(34, 164, 86, 32, 8, color::CARD_DARK);
    disp_->drawRoundRect(34, 164, 86, 32, 8, color::OK_GREEN);
    disp_->drawTextCentered(77, 176, "HW TEST", color::OK_GREEN, 1);

    disp_->fillRoundRect(126, 164, 80, 32, 8, color::CARD_DARK);
    disp_->drawRoundRect(126, 164, 80, 32, 8, color::BORDER_DARK);
    disp_->drawTextCentered(166, 176, "SLEEP", color::TEXT_MUTED, 1);

    drawPageDots(2, 3);
}

void UiManager::renderSelfTest() {
    // Hardware Bring-Up & Solder Verification Screen (All 4 Mics + I2C + IMU + SD + VBAT + Touch)
    disp_->drawCircle(120, 120, 118, color::BORDER_DARK);
    disp_->drawTextCentered(120, 22, "HW SELF-TEST", color::TEXT_WHITE, 1);

    // Row 1: Chip probe pass/fail pills
    auto chipPill = [&](int x, int y, const char* name, bool ok) {
        disp_->fillRoundRect(x, y, 42, 18, 4, color::CARD_DARK);
        disp_->drawRoundRect(x, y, 42, 18, 4, ok ? color::OK_GREEN : color::REC_RED);
        disp_->drawTextCentered(x + 21, y + 6, name, ok ? color::OK_GREEN : color::REC_RED, 1);
    };
    chipPill(34,  40, "ADC", state_->hw.es7210Ok);
    chipPill(80,  40, "TP",  state_->hw.cst816dOk);
    chipPill(126, 40, "IMU", state_->hw.qmi8658aOk);
    chipPill(172, 40, "SD",  state_->hw.sdOk);

    // Row 2: VBAT & SW1 press count
    char statLine[36];
    snprintf(statLine, sizeof(statLine), "VBAT %.2fV  SW1:%lu",
             state_->batteryVolt, static_cast<unsigned long>(state_->btnPressCount));
    disp_->drawTextCentered(120, 66, statLine, color::TEXT_MUTED, 1);

    // Row 3: 4 Independent MEMS Mic Live Level Bars (Tap MK1..MK4 holes to verify!)
    const char* micLbl[4] = {"M1", "M2", "M3", "M4"};
    for (int i = 0; i < 4; ++i) {
        int bx = 46 + i * 40;
        float norm = constrain((state_->micRmsDb[i] + 60.0f) / 52.0f, 0.0f, 1.0f);
        int barH = max(3, static_cast<int>(norm * 54.0f));
        disp_->drawRect(bx, 82, 26, 56, color::BORDER_DARK);
        uint16_t col = (norm > 0.72f) ? color::REC_RED : color::OK_GREEN;
        disp_->fillRect(bx + 2, 136 - barH, 22, barH, col);
        disp_->drawTextCentered(bx + 13, 142, micLbl[i], color::TEXT_WHITE, 1);
    }

    // Row 4: Mini IMU Bubble Level (left) + Touch Crosshair telemetry (right)
    int imuCx = 82, imuCy = 176;
    disp_->drawCircle(imuCx, imuCy, 18, color::BORDER_DARK);
    int bDx = constrain(static_cast<int>(state_->imuRollDeg * 0.4f), -13, 13);
    int bDy = constrain(static_cast<int>(state_->imuPitchDeg * 0.4f), -13, 13);
    disp_->fillCircle(imuCx + bDx, imuCy + bDy, 4, color::OK_GREEN);

    char tpBuf[24];
    snprintf(tpBuf, sizeof(tpBuf), "TP:%d,%d", state_->lastTouchX, state_->lastTouchY);
    disp_->drawText(114, 168, tpBuf, color::TEXT_MUTED, 1);
    char imuBuf[24];
    snprintf(imuBuf, sizeof(imuBuf), "P:%+.0f R:%+.0f", state_->imuPitchDeg, state_->imuRollDeg);
    disp_->drawText(114, 180, imuBuf, color::TEXT_DIM, 1);

    // Bottom EXIT pill
    disp_->fillRoundRect(84, 202, 72, 22, 11, color::CARD_DARK);
    disp_->drawTextCentered(120, 210, "EXIT", color::TEXT_WHITE, 1);
}

}  // namespace xlq::ui
