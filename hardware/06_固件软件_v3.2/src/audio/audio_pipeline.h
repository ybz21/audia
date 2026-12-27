#pragma once
/**
 * 4-Mic ES7210 TDM-I2S Capture + Beamforming + PSRAM Lock-Free Ring Buffers
 * Runs on ESP32-S3 Core 1 at high FreeRTOS priority for zero audio drops.
 */

#include <stdint.h>
#include <stddef.h>
#include "app_config.h"

namespace xlq::audio {

class PsramRingBuffer {
public:
    bool init(size_t capacityBytes);
    void clear();
    size_t write(const uint8_t* data, size_t len);
    size_t read(uint8_t* dst, size_t maxLen);
    size_t available() const;

private:
    uint8_t* buf_ = nullptr;
    size_t cap_ = 0;
    volatile size_t head_ = 0;
    volatile size_t tail_ = 0;
};

class AudioPipeline {
public:
    static constexpr uint32_t SAMPLE_RATE = 16000;
    static constexpr uint8_t  TDM_SLOTS   = 4;

    bool begin(RuntimeState* state, const DeviceConfig* cfg);
    void setRecording(bool active, bool feedWsStream);
    void setBeamformMode(BeamformMode mode) { bfMode_ = mode; }

    // Consumers (called from SD writer task and Audia WS task on Core 0)
    size_t readSdPcm(uint8_t* dst, size_t maxBytes) { return sdRing_.read(dst, maxBytes); }
    size_t availableSdPcm() const { return sdRing_.available(); }
    size_t readWsPcm(uint8_t* dst, size_t maxBytes) { return wsRing_.read(dst, maxBytes); }
    size_t availableWsPcm() const { return wsRing_.available(); }

private:
    static void captureTaskEntry(void* arg);
    void captureLoop();

    RuntimeState* state_ = nullptr;
    const DeviceConfig* cfg_ = nullptr;
    volatile bool recording_ = false;
    volatile bool feedWs_ = false;
    volatile BeamformMode bfMode_ = BeamformMode::OMNI_4MIC_SUM;

    PsramRingBuffer sdRing_;
    PsramRingBuffer wsRing_;
    void* rxChanHandle_ = nullptr;

    // 80 Hz DC-blocking 1st-order HPF state
    float hpfPrevX_ = 0.0f;
    float hpfPrevY_ = 0.0f;
};

}  // namespace xlq::audio
