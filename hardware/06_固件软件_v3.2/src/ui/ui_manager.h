#pragma once
/**
 * 1.28" 240x240 Circular Touch UI Manager (5 Screens incl. Solder Self-Test)
 * Follows Audia commercial industrial design rules: zero emojis, zero purple glow,
 * crisp obsidian + white + Audia recording red (#DC2626) + emerald online (#10B981).
 */

#include <functional>
#include "app_config.h"
#include "drivers/gc9a01_display.h"
#include "drivers/cst816d_touch.h"

namespace xlq::ui {

enum class ScreenId : uint8_t {
    HOME = 0,
    RECORDING = 1,
    SYNC = 2,
    SETTINGS = 3,
    SELFTEST = 4,
};

struct UiCallbacks {
    std::function<void()> onToggleRecord;
    std::function<void()> onSyncNow;
    std::function<void()> onCycleSyncMode;
    std::function<void()> onToggleApPortal;
    std::function<void()> onCycleBrightness;
    std::function<void()> onEnterSleep;
};

class UiManager {
public:
    void begin(drivers::Gc9a01Display* disp, DeviceConfig* cfg, RuntimeState* state, UiCallbacks cbs);
    void setScreen(ScreenId id);
    ScreenId currentScreen() const { return screen_; }
    void handleTouch(const drivers::TouchEvent& ev);
    void render();

private:
    void renderHome();
    void renderRecording();
    void renderSync();
    void renderSettings();
    void renderSelfTest();
    void drawPageDots(uint8_t activeIdx, uint8_t total);
    void drawOuterBatteryArc();

    drivers::Gc9a01Display* disp_ = nullptr;
    DeviceConfig* cfg_ = nullptr;
    RuntimeState* state_ = nullptr;
    UiCallbacks cbs_;
    ScreenId screen_ = ScreenId::HOME;
    uint32_t lastRenderMs_ = 0;
};

}  // namespace xlq::ui
