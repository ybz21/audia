#include "power_button.h"
#include "board_pins_v3_2.h"
#include <Arduino.h>
#include <esp_sleep.h>

namespace xlq::drivers {

void PowerButton::begin() {
    pinMode(pins::BTN_PWR, INPUT_PULLUP);
    analogReadResolution(12);
    analogSetPinAttenuation(pins::BAT_ADC, ADC_11db); // Covers 0..2.5V (VBAT up to 5.0V via 1/2 divider)
}

ButtonAction PowerButton::pollButton() {
    uint32_t now = millis();
    bool isDown = (digitalRead(pins::BTN_PWR) == LOW);

    if (isDown && !pressed_) {
        pressed_ = true;
        pressStartMs_ = now;
        longFired_ = false;
        superLongFired_ = false;
    } else if (isDown && pressed_) {
        uint32_t held = now - pressStartMs_;
        if (!longFired_ && held >= 1400) {
            longFired_ = true;
            clickCount_ = 0;
            return ButtonAction::LONG_PRESS;
        }
        if (!superLongFired_ && held >= 3500) {
            superLongFired_ = true;
            return ButtonAction::SUPER_LONG_HOLD;
        }
    } else if (!isDown && pressed_) {
        pressed_ = false;
        uint32_t held = now - pressStartMs_;
        if (!longFired_ && held >= 35) {
            clickCount_++;
            lastReleaseMs_ = now;
        }
    }

    if (clickCount_ > 0 && !pressed_ && (now - lastReleaseMs_ > 300)) {
        ButtonAction act = (clickCount_ >= 2) ? ButtonAction::DOUBLE_PRESS : ButtonAction::SHORT_PRESS;
        clickCount_ = 0;
        return act;
    }
    return ButtonAction::NONE;
}

uint8_t PowerButton::voltageToSocPct(float v) {
    // Standard 1S 3.7V LiPo discharge curve (380mAh @ ~0.2C)
    struct Pt { float v; uint8_t pct; };
    static constexpr Pt kCurve[] = {
        {4.18f, 100}, {4.08f, 90}, {3.98f, 80}, {3.90f, 70},
        {3.84f, 60},  {3.79f, 50}, {3.75f, 40}, {3.71f, 30},
        {3.66f, 20},  {3.56f, 10}, {3.42f, 4},  {3.30f, 0}
    };
    if (v >= kCurve[0].v) return 100;
    constexpr int N = sizeof(kCurve) / sizeof(kCurve[0]);
    if (v <= kCurve[N - 1].v) return 0;
    for (int i = 0; i < N - 1; ++i) {
        if (v >= kCurve[i + 1].v) {
            float t = (v - kCurve[i + 1].v) / (kCurve[i].v - kCurve[i + 1].v);
            return static_cast<uint8_t>(kCurve[i + 1].pct + t * (kCurve[i].pct - kCurve[i + 1].pct) + 0.5f);
        }
    }
    return 0;
}

void PowerButton::sampleBattery(float& outVolt, uint8_t& outPct, bool& outCharging) {
    uint32_t sumMv = 0;
    for (int i = 0; i < 8; ++i) {
        sumMv += analogReadMilliVolts(pins::BAT_ADC);
    }
    float v = (static_cast<float>(sumMv) / 8000.0f) * pins::BAT_DIV_RATIO;
    if (!emaInit_) {
        emaVolt_ = v;
        prevTrendVolt_ = v;
        lastTrendMs_ = millis();
        emaInit_ = true;
    } else {
        emaVolt_ = emaVolt_ * 0.85f + v * 0.15f;
    }

    // Charging heuristic: VBAT > 4.22V or steady positive slope over 20s
    uint32_t now = millis();
    if (emaVolt_ > 4.21f) {
        chargingHint_ = true;
    } else if (now - lastTrendMs_ > 20000) {
        float dv = emaVolt_ - prevTrendVolt_;
        if (dv > 0.015f) chargingHint_ = true;
        else if (dv < -0.008f) chargingHint_ = false;
        prevTrendVolt_ = emaVolt_;
        lastTrendMs_ = now;
    }

    outVolt = emaVolt_;
    outPct = voltageToSocPct(emaVolt_);
    outCharging = chargingHint_;
}

void PowerButton::enterDeepSleep() {
    // Wait for button release so we don't immediately re-trigger EXT0 LOW wakeup
    while (digitalRead(pins::BTN_PWR) == LOW) {
        delay(20);
    }
    delay(80);
    esp_sleep_enable_ext0_wakeup(static_cast<gpio_num_t>(pins::BTN_PWR), 0);
    esp_deep_sleep_start();
}

}  // namespace xlq::drivers
