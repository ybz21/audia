#pragma once
/**
 * Power, Battery ADC (GPIO1, 100k/100k divider) & Side Button SW1 (GPIO2, EXT0 wakeup)
 */

#include <stdint.h>

namespace xlq::drivers {

enum class ButtonAction : uint8_t {
    NONE = 0,
    SHORT_PRESS,
    DOUBLE_PRESS,
    LONG_PRESS,      // >= 1.4s -> Start / Stop Recording
    SUPER_LONG_HOLD, // >= 3.5s -> Enter Deep Sleep
};

class PowerButton {
public:
    void begin();
    ButtonAction pollButton();
    void sampleBattery(float& outVolt, uint8_t& outPct, bool& outCharging);
    void enterDeepSleep();

private:
    static uint8_t voltageToSocPct(float v);

    // Button state machine
    bool prevRaw_ = true; // Active LOW
    bool pressed_ = false;
    uint32_t pressStartMs_ = 0;
    uint32_t lastReleaseMs_ = 0;
    uint8_t clickCount_ = 0;
    bool longFired_ = false;
    bool superLongFired_ = false;

    // Battery smoothing
    float emaVolt_ = 3.90f;
    bool emaInit_ = false;
    float prevTrendVolt_ = 3.90f;
    uint32_t lastTrendMs_ = 0;
    bool chargingHint_ = false;
};

}  // namespace xlq::drivers
