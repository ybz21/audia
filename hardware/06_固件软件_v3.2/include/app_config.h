#pragma once
/**
 * 心力球 XinLiQiu v3.2 — Persistent Config & Shared Runtime State
 */

#include <stdint.h>
#include <Arduino.h>

namespace xlq {

enum class SyncMode : uint8_t {
    OFFLINE_AUTO_UPLOAD = 0,     // Record to TF card, auto-upload when Wi-Fi connected (best battery)
    LIVE_STREAM_PLUS_BACKUP = 1, // Stream to Audia /ws/realtime + simultaneous TF WAV backup
    OFFLINE_ONLY = 2,            // Pure offline TF card recording (airplane / ultra low power)
};

enum class BeamformMode : uint8_t {
    OMNI_4MIC_SUM = 0,           // Coherent 4-mic sum (+6dB SNR, best all-around clip pickup)
    FRONT_CARDIOID = 1,          // Slight front-pair preference (MK1+MK2 weighted)
    SINGLE_MIC1 = 2,             // Raw MK1 diagnostic fallback
};

struct DeviceConfig {
    char wifiSsid[64]       = "";
    char wifiPass[64]       = "";
    char audiaHost[64]      = "192.168.1.100";
    uint16_t audiaPort      = 8900;
    bool audiaUseTls        = true;
    bool audiaInsecureTls   = true;   // Allow Audia auto-generated LAN self-signed cert
    char deviceName[32]     = "XinLiQiu-v3.2";

    SyncMode syncMode       = SyncMode::OFFLINE_AUTO_UPLOAD;
    BeamformMode bfMode     = BeamformMode::OMNI_4MIC_SUM;
    uint8_t micGainDb       = 24;     // ES7210 PGA gain (0..37 dB, 3dB steps)
    uint8_t brightnessPct   = 75;     // 15..100%
    uint16_t screenDimSec   = 15;     // Dim after N seconds idle
    uint16_t screenOffSec   = 35;     // Screen off after N seconds idle
    bool raiseToWake        = true;
    bool doubleTapRecord    = true;
    bool enableBle          = true;
};

struct HardwareHealth {
    bool es7210Ok   = false;
    bool cst816dOk  = false;
    bool qmi8658aOk = false;
    bool sdOk       = false;
    uint8_t qmiAddr = 0;
    uint64_t sdTotalMB = 0;
    uint64_t sdFreeMB  = 0;
};

struct RuntimeState {
    // Recording
    bool isRecording          = false;
    uint32_t recElapsedSec    = 0;
    uint32_t recBookmarkCount = 0;
    char recFileName[64]      = "";
    float micRmsDb[4]         = {-60.f, -60.f, -60.f, -60.f};
    float monoLevel01         = 0.0f; // Normalized 0..1 for UI waveform
    float waveformHist[32]    = {0};
    uint8_t waveformHead      = 0;

    // Power
    float batteryVolt         = 3.90f;
    uint8_t batteryPct        = 80;
    bool isCharging           = false;

    // Network & Audia Sync
    bool wifiConnected        = false;
    bool apPortalActive       = false;
    bool audiaOnline          = false;
    bool wsStreaming          = false;
    char ipAddr[24]           = "";
    char liveSpeaker[48]      = "";
    char liveText[128]        = "";
    uint16_t pendingUploads   = 0;
    bool isUploading          = false;
    uint8_t uploadProgressPct = 0;
    char uploadingFile[64]    = "";

    // IMU & Self-Test Telemetry
    float imuAx = 0, imuAy = 0, imuAz = 1.0f;
    float imuPitchDeg = 0, imuRollDeg = 0;
    int16_t lastTouchX = 120, lastTouchY = 120;
    uint32_t btnPressCount = 0;

    HardwareHealth hw;
};

class NvsConfigStore {
public:
    static bool load(DeviceConfig& cfg);
    static bool save(const DeviceConfig& cfg);
    static void resetDefaults(DeviceConfig& cfg);
};

}  // namespace xlq
