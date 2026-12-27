#pragma once
/**
 * Everest Semi ES7210 4-Channel Audio ADC Driver (I2C Control)
 * Configured for 4x Goertek S08OB381-026 Analog MEMS Mics in TDM-I2S 16kHz 16-bit mode.
 */

#include <stdint.h>
#include <Wire.h>

namespace xlq::drivers {

class Es7210 {
public:
    explicit Es7210(TwoWire& wire, uint8_t addr = 0x40) : wire_(wire), addr_(addr) {}

    bool probe();
    bool begin(uint32_t sampleRateHz = 16000, uint8_t gainDb = 24);
    bool setMicGainDb(uint8_t gainDb);
    bool setChannelGainDb(uint8_t chIndex0to3, uint8_t gainDb);
    bool setMute(bool mute);
    bool enterSleep();
    bool wakeUp();
    bool isReady() const { return ready_; }

private:
    bool writeReg(uint8_t reg, uint8_t val);
    bool readReg(uint8_t reg, uint8_t& val);
    static uint8_t dbToGainReg(uint8_t gainDb);

    TwoWire& wire_;
    uint8_t addr_;
    bool ready_ = false;
    uint8_t currentGainDb_ = 24;
};

}  // namespace xlq::drivers
