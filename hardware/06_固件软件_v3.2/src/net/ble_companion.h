#pragma once
/**
 * Low-Power BLE Companion GATT Service (Battery + Remote Control + Provisioning)
 */

#include <functional>
#include <Arduino.h>
#include "app_config.h"

namespace xlq::net {

class BleCompanion {
public:
    using CommandCallback = std::function<void(const String& cmd)>;

    void begin(DeviceConfig* cfg, RuntimeState* state, CommandCallback onCommand);
    void updateTelemetry(); // Pushes battery & recording status notifications when connected

private:
    DeviceConfig* cfg_ = nullptr;
    RuntimeState* state_ = nullptr;
    CommandCallback onCommand_;
    bool started_ = false;
    uint32_t lastNotifyMs_ = 0;
};

}  // namespace xlq::net
