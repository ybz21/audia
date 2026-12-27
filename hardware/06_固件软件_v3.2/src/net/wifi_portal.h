#pragma once
/**
 * Wi-Fi STA Manager, NTP Sync, Captive-Portal AP & Local Web Console
 * Clean light-mode commercial web UI matching Audia design language (zero emojis).
 */

#include <functional>
#include <WebServer.h>
#include <DNSServer.h>
#include "app_config.h"
#include "storage/sd_recorder.h"

namespace xlq::net {

class WifiPortal {
public:
    using TriggerCallback = std::function<void()>;

    void begin(DeviceConfig* cfg, RuntimeState* state, storage::SdRecorder* sd);
    void loop();
    void startConfigAp();
    void stopConfigAp();
    void setOnConfigSaved(TriggerCallback cb) { onConfigSaved_ = cb; }
    void setOnSyncRequested(TriggerCallback cb) { onSyncReq_ = cb; }

private:
    void setupHttpRoutes();
    void handleRootPage();
    void handleSaveConfig();
    void handleApiStatus();
    void handleDownloadFile();
    void handleDeleteFile();
    void handleTriggerSync();

    DeviceConfig* cfg_ = nullptr;
    RuntimeState* state_ = nullptr;
    storage::SdRecorder* sd_ = nullptr;

    WebServer server_{80};
    DNSServer dns_;
    bool httpStarted_ = false;
    bool apRunning_ = false;
    bool ntpConfigured_ = false;
    uint32_t lastWifiTryMs_ = 0;

    TriggerCallback onConfigSaved_;
    TriggerCallback onSyncReq_;
};

}  // namespace xlq::net
