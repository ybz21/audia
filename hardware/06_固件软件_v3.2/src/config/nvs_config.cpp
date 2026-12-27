#include "app_config.h"
#include <Preferences.h>

namespace xlq {

static constexpr const char* kNvsNs = "xlq_v32";

void NvsConfigStore::resetDefaults(DeviceConfig& cfg) {
    cfg = DeviceConfig{};
}

bool NvsConfigStore::load(DeviceConfig& cfg) {
    resetDefaults(cfg);
    Preferences prefs;
    if (!prefs.begin(kNvsNs, true)) {
        return false;
    }
    prefs.getString("ssid", cfg.wifiSsid, sizeof(cfg.wifiSsid));
    prefs.getString("pass", cfg.wifiPass, sizeof(cfg.wifiPass));
    String host = prefs.getString("host", cfg.audiaHost);
    strncpy(cfg.audiaHost, host.c_str(), sizeof(cfg.audiaHost) - 1);
    cfg.audiaPort = prefs.getUShort("port", cfg.audiaPort);
    cfg.audiaUseTls = prefs.getBool("tls", cfg.audiaUseTls);
    cfg.audiaInsecureTls = prefs.getBool("insec", cfg.audiaInsecureTls);
    String name = prefs.getString("name", cfg.deviceName);
    strncpy(cfg.deviceName, name.c_str(), sizeof(cfg.deviceName) - 1);

    uint8_t sm = prefs.getUChar("smode", static_cast<uint8_t>(cfg.syncMode));
    cfg.syncMode = (sm <= 2) ? static_cast<SyncMode>(sm) : SyncMode::OFFLINE_AUTO_UPLOAD;
    uint8_t bf = prefs.getUChar("bfmode", static_cast<uint8_t>(cfg.bfMode));
    cfg.bfMode = (bf <= 2) ? static_cast<BeamformMode>(bf) : BeamformMode::OMNI_4MIC_SUM;

    cfg.micGainDb = constrain(prefs.getUChar("gain", cfg.micGainDb), (uint8_t)0, (uint8_t)37);
    cfg.brightnessPct = constrain(prefs.getUChar("bri", cfg.brightnessPct), (uint8_t)15, (uint8_t)100);
    cfg.screenDimSec = prefs.getUShort("dim", cfg.screenDimSec);
    cfg.screenOffSec = prefs.getUShort("off", cfg.screenOffSec);
    cfg.raiseToWake = prefs.getBool("rtw", cfg.raiseToWake);
    cfg.doubleTapRecord = prefs.getBool("dtap", cfg.doubleTapRecord);
    cfg.enableBle = prefs.getBool("ble", cfg.enableBle);

    prefs.end();
    return true;
}

bool NvsConfigStore::save(const DeviceConfig& cfg) {
    Preferences prefs;
    if (!prefs.begin(kNvsNs, false)) {
        return false;
    }
    prefs.putString("ssid", cfg.wifiSsid);
    prefs.putString("pass", cfg.wifiPass);
    prefs.putString("host", cfg.audiaHost);
    prefs.putUShort("port", cfg.audiaPort);
    prefs.putBool("tls", cfg.audiaUseTls);
    prefs.putBool("insec", cfg.audiaInsecureTls);
    prefs.putString("name", cfg.deviceName);

    prefs.putUChar("smode", static_cast<uint8_t>(cfg.syncMode));
    prefs.putUChar("bfmode", static_cast<uint8_t>(cfg.bfMode));
    prefs.putUChar("gain", cfg.micGainDb);
    prefs.putUChar("bri", cfg.brightnessPct);
    prefs.putUShort("dim", cfg.screenDimSec);
    prefs.putUShort("off", cfg.screenOffSec);
    prefs.putBool("rtw", cfg.raiseToWake);
    prefs.putBool("dtap", cfg.doubleTapRecord);
    prefs.putBool("ble", cfg.enableBle);

    prefs.end();
    return true;
}

}  // namespace xlq
