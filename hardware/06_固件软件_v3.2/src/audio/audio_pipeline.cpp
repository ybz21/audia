#include "audio_pipeline.h"
#include "board_pins_v3_2.h"
#include <Arduino.h>
#include <driver/i2s_tdm.h>
#include <esp_heap_caps.h>
#include <math.h>
#include <string.h>

namespace xlq::audio {

bool PsramRingBuffer::init(size_t capacityBytes) {
    cap_ = capacityBytes;
    buf_ = static_cast<uint8_t*>(heap_caps_malloc(cap_, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    if (!buf_) {
        cap_ = min(capacityBytes, (size_t)(64 * 1024));
        buf_ = static_cast<uint8_t*>(malloc(cap_));
    }
    head_ = tail_ = 0;
    return buf_ != nullptr;
}

void PsramRingBuffer::clear() {
    head_ = tail_ = 0;
}

size_t PsramRingBuffer::available() const {
    size_t h = head_, t = tail_;
    return (h >= t) ? (h - t) : (cap_ - t + h);
}

size_t PsramRingBuffer::write(const uint8_t* data, size_t len) {
    if (!buf_ || len == 0) return 0;
    size_t h = head_, t = tail_;
    size_t freeSpace = (t > h) ? (t - h - 1) : (cap_ - h + t - 1);
    size_t toWrite = (len > freeSpace) ? freeSpace : len;
    if (toWrite == 0) return 0;

    size_t first = min(toWrite, cap_ - h);
    memcpy(buf_ + h, data, first);
    if (toWrite > first) {
        memcpy(buf_, data + first, toWrite - first);
    }
    head_ = (h + toWrite) % cap_;
    return toWrite;
}

size_t PsramRingBuffer::read(uint8_t* dst, size_t maxLen) {
    if (!buf_ || maxLen == 0) return 0;
    size_t h = head_, t = tail_;
    size_t avail = (h >= t) ? (h - t) : (cap_ - t + h);
    size_t toRead = (maxLen > avail) ? avail : maxLen;
    if (toRead == 0) return 0;

    size_t first = min(toRead, cap_ - t);
    memcpy(dst, buf_ + t, first);
    if (toRead > first) {
        memcpy(dst + first, buf_, toRead - first);
    }
    tail_ = (t + toRead) % cap_;
    return toRead;
}

bool AudioPipeline::begin(RuntimeState* state, const DeviceConfig* cfg) {
    state_ = state;
    cfg_ = cfg;
    bfMode_ = cfg ? cfg->bfMode : BeamformMode::OMNI_4MIC_SUM;

    // 1 MB PSRAM for SD write shock absorber (32s @ 16kHz mono), 512 KB for WS streaming
    if (!sdRing_.init(1024 * 1024)) return false;
    if (!wsRing_.init(512 * 1024)) return false;

    // Configure ESP32-S3 I2S_NUM_0 in 4-slot TDM Master RX mode matching ES7210
    i2s_chan_handle_t rxHandle = nullptr;
    i2s_chan_config_t chanCfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    chanCfg.dma_desc_num = 8;
    chanCfg.dma_frame_num = 256;
    if (i2s_new_channel(&chanCfg, nullptr, &rxHandle) != ESP_OK) {
        return false;
    }

    i2s_tdm_config_t tdmCfg = {
        .clk_cfg = {
            .sample_rate_hz = SAMPLE_RATE,
            .clk_src = I2S_CLK_SRC_DEFAULT,
            .mclk_multiple = I2S_MCLK_MULTIPLE_256, // 4.096 MHz for 16 kHz
        },
        .slot_cfg = I2S_TDM_PHILIPS_SLOT_DEFAULT_CONFIG(
            I2S_DATA_BIT_WIDTH_16BIT,
            I2S_SLOT_MODE_STEREO,
            static_cast<i2s_tdm_slot_mask_t>(
                I2S_TDM_SLOT0 | I2S_TDM_SLOT1 | I2S_TDM_SLOT2 | I2S_TDM_SLOT3)
        ),
        .gpio_cfg = {
            .mclk = static_cast<gpio_num_t>(pins::I2S_MCLK),
            .bclk = static_cast<gpio_num_t>(pins::I2S_SCLK),
            .ws   = static_cast<gpio_num_t>(pins::I2S_LRCK),
            .dout = I2S_GPIO_UNUSED,
            .din  = static_cast<gpio_num_t>(pins::I2S_DOUT),
            .invert_flags = { .mclk_inv = false, .bclk_inv = false, .ws_inv = false },
        },
    };

    if (i2s_channel_init_tdm_mode(rxHandle, &tdmCfg) != ESP_OK) {
        i2s_del_channel(rxHandle);
        return false;
    }
    if (i2s_channel_enable(rxHandle) != ESP_OK) {
        i2s_del_channel(rxHandle);
        return false;
    }

    rxChanHandle_ = rxHandle;
    xTaskCreatePinnedToCore(captureTaskEntry, "xlq_audio", 6144, this, 5, nullptr, 1);
    return true;
}

void AudioPipeline::setRecording(bool active, bool feedWsStream) {
    if (active) {
        sdRing_.clear();
        wsRing_.clear();
    }
    feedWs_ = feedWsStream;
    recording_ = active;
}

void AudioPipeline::captureTaskEntry(void* arg) {
    static_cast<AudioPipeline*>(arg)->captureLoop();
}

void AudioPipeline::captureLoop() {
    constexpr size_t kFramesPerBlock = 256; // 16 ms @ 16 kHz
    static int16_t rawTdm[kFramesPerBlock * TDM_SLOTS];
    static int16_t monoOut[kFramesPerBlock];

    // 80 Hz high-pass alpha = RC / (RC + dt), RC = 1/(2*pi*80)
    constexpr float kHpfAlpha = 0.9695f;
    auto rxHandle = static_cast<i2s_chan_handle_t>(rxChanHandle_);

    while (true) {
        size_t bytesRead = 0;
        esp_err_t err = i2s_channel_read(rxHandle, rawTdm, sizeof(rawTdm), &bytesRead, pdMS_TO_TICKS(100));
        if (err != ESP_OK || bytesRead == 0) {
            vTaskDelay(pdMS_TO_TICKS(5));
            continue;
        }

        size_t frames = bytesRead / (sizeof(int16_t) * TDM_SLOTS);
        if (frames == 0) continue;

        double chSq[4] = {0, 0, 0, 0};
        double monoSq = 0;

        for (size_t i = 0; i < frames; ++i) {
            int16_t m0 = rawTdm[i * 4 + 0];
            int16_t m1 = rawTdm[i * 4 + 1];
            int16_t m2 = rawTdm[i * 4 + 2];
            int16_t m3 = rawTdm[i * 4 + 3];

            chSq[0] += static_cast<double>(m0) * m0;
            chSq[1] += static_cast<double>(m1) * m1;
            chSq[2] += static_cast<double>(m2) * m2;
            chSq[3] += static_cast<double>(m3) * m3;

            // 4-mic beamforming / spatial combination
            float mixed = 0.0f;
            switch (bfMode_) {
                case BeamformMode::FRONT_CARDIOID:
                    // Weight top/front pair (MK1+MK2) higher for lapel speech direction
                    mixed = (0.35f * m0 + 0.35f * m1 + 0.15f * m2 + 0.15f * m3);
                    break;
                case BeamformMode::SINGLE_MIC1:
                    mixed = static_cast<float>(m0);
                    break;
                case BeamformMode::OMNI_4MIC_SUM:
                default:
                    // Coherent 4-mic sum (+6 dB uncorrelated noise floor reduction)
                    mixed = 0.25f * (static_cast<float>(m0) + m1 + m2 + m3);
                    break;
            }

            // 80 Hz DC-blocking high-pass filter (eliminates wind/clothing rumble)
            float y = kHpfAlpha * (hpfPrevY_ + mixed - hpfPrevX_);
            hpfPrevX_ = mixed;
            hpfPrevY_ = y;

            // Soft knee limiter to prevent hard digital clipping on loud speech
            float norm = y / 32768.0f;
            if (fabsf(norm) > 0.85f) {
                norm = tanhf(norm);
            }
            int32_t sample = static_cast<int32_t>(norm * 32767.0f);
            if (sample > 32767) sample = 32767;
            if (sample < -32768) sample = -32768;

            monoOut[i] = static_cast<int16_t>(sample);
            monoSq += static_cast<double>(sample) * sample;
        }

        // Update telemetry for live waveform & 4-mic bring-up self-test
        if (state_) {
            for (int c = 0; c < 4; ++c) {
                float rms = sqrtf(static_cast<float>(chSq[c] / frames)) / 32768.0f;
                float db = (rms > 1e-5f) ? (20.0f * log10f(rms)) : -72.0f;
                state_->micRmsDb[c] = state_->micRmsDb[c] * 0.55f + db * 0.45f;
            }
            float mRms = sqrtf(static_cast<float>(monoSq / frames)) / 32768.0f;
            float mDb = (mRms > 1e-5f) ? (20.0f * log10f(mRms)) : -60.0f;
            float level01 = constrain((mDb + 54.0f) / 48.0f, 0.0f, 1.0f);
            state_->monoLevel01 = state_->monoLevel01 * 0.4f + level01 * 0.6f;

            // Push into 32-bar rolling waveform history every ~48ms
            static uint8_t dec = 0;
            if (++dec >= 3) {
                dec = 0;
                state_->waveformHist[state_->waveformHead] = state_->monoLevel01;
                state_->waveformHead = (state_->waveformHead + 1) % 32;
            }
        }

        if (recording_) {
            size_t outBytes = frames * sizeof(int16_t);
            sdRing_.write(reinterpret_cast<const uint8_t*>(monoOut), outBytes);
            if (feedWs_) {
                wsRing_.write(reinterpret_cast<const uint8_t*>(monoOut), outBytes);
            }
        }
    }
}

}  // namespace xlq::audio
