#include "es7210.h"
#include <Arduino.h>

namespace xlq::drivers {

namespace {
// ES7210 Official Register Map
constexpr uint8_t REG_RESET       = 0x00;
constexpr uint8_t REG_CLK_OFF     = 0x01;
constexpr uint8_t REG_MAIN_CLK    = 0x02;
constexpr uint8_t REG_MASTER_CLK  = 0x03;
constexpr uint8_t REG_LRCK_DIVH   = 0x04;
constexpr uint8_t REG_LRCK_DIVL   = 0x05;
constexpr uint8_t REG_POWER_DOWN  = 0x06;
constexpr uint8_t REG_OSR         = 0x07;
constexpr uint8_t REG_MODE_CFG    = 0x08;
constexpr uint8_t REG_TIME_CTL0   = 0x09;
constexpr uint8_t REG_TIME_CTL1   = 0x0A;
constexpr uint8_t REG_SDP_IF1     = 0x11;
constexpr uint8_t REG_SDP_IF2     = 0x12;
constexpr uint8_t REG_ADC_AUTO    = 0x13;
constexpr uint8_t REG_ADC34_MUTE  = 0x14;
constexpr uint8_t REG_ADC12_MUTE  = 0x15;
constexpr uint8_t REG_ADC34_HPF2  = 0x20;
constexpr uint8_t REG_ADC34_HPF1  = 0x21;
constexpr uint8_t REG_ADC12_HPF2  = 0x22;
constexpr uint8_t REG_ADC12_HPF1  = 0x23;
constexpr uint8_t REG_ANALOG      = 0x40;
constexpr uint8_t REG_MIC12_BIAS  = 0x41;
constexpr uint8_t REG_MIC34_BIAS  = 0x42;
constexpr uint8_t REG_MIC1_GAIN   = 0x43;
constexpr uint8_t REG_MIC2_GAIN   = 0x44;
constexpr uint8_t REG_MIC3_GAIN   = 0x45;
constexpr uint8_t REG_MIC4_GAIN   = 0x46;
constexpr uint8_t REG_MIC1_PWR    = 0x47;
constexpr uint8_t REG_MIC2_PWR    = 0x48;
constexpr uint8_t REG_MIC3_PWR    = 0x49;
constexpr uint8_t REG_MIC4_PWR    = 0x4A;
constexpr uint8_t REG_MIC12_PWR   = 0x4B;
constexpr uint8_t REG_MIC34_PWR   = 0x4C;
}  // namespace

bool Es7210::writeReg(uint8_t reg, uint8_t val) {
    wire_.beginTransmission(addr_);
    wire_.write(reg);
    wire_.write(val);
    return wire_.endTransmission() == 0;
}

bool Es7210::readReg(uint8_t reg, uint8_t& val) {
    wire_.beginTransmission(addr_);
    wire_.write(reg);
    if (wire_.endTransmission(false) != 0) return false;
    if (wire_.requestFrom(addr_, (uint8_t)1) != 1) return false;
    val = wire_.read();
    return true;
}

bool Es7210::probe() {
    uint8_t v = 0;
    return readReg(REG_CLK_OFF, v);
}

uint8_t Es7210::dbToGainReg(uint8_t gainDb) {
    // ES7210 MICx_GAIN[3:0]: 0=0dB, 1=3dB ... 10=30dB, 11=33dB, 12=34.5dB, 13=36dB, 14=37.5dB
    // Bit 4 enables PGA boost stage (0x10 | code)
    uint8_t code = 8; // 24 dB default
    if (gainDb >= 37) code = 14;
    else if (gainDb >= 36) code = 13;
    else if (gainDb >= 34) code = 12;
    else if (gainDb >= 33) code = 11;
    else code = gainDb / 3;
    return static_cast<uint8_t>(0x10 | (code & 0x0F));
}

bool Es7210::begin(uint32_t sampleRateHz, uint8_t gainDb) {
    (void)sampleRateHz; // ESP32-S3 drives MCLK = 256 * Fs (4.096 MHz for 16 kHz)
    if (!probe()) {
        ready_ = false;
        return false;
    }

    currentGainDb_ = gainDb;

    // 1. Software reset
    if (!writeReg(REG_RESET, 0xFF)) return false;
    delay(10);
    if (!writeReg(REG_RESET, 0x32)) return false;

    // 2. Power-up timers & analog reference stabilization
    writeReg(REG_TIME_CTL0, 0x30);
    writeReg(REG_TIME_CTL1, 0x30);

    // 3. Enable digital high-pass filter on all 4 channels (removes MEMS DC offset)
    writeReg(REG_ADC34_HPF2, 0x0A);
    writeReg(REG_ADC34_HPF1, 0x2A);
    writeReg(REG_ADC12_HPF2, 0x0A);
    writeReg(REG_ADC12_HPF1, 0x2A);

    // 4. Slave mode (ESP32-S3 generates MCLK/SCLK/LRCK)
    writeReg(REG_MODE_CFG, 0x10);

    // 5. Analog block power & MICBIAS = 2.87V (optimal for Goertek S08OB381-026)
    writeReg(REG_ANALOG, 0xC3);
    writeReg(REG_MIC12_BIAS, 0x70);
    writeReg(REG_MIC34_BIAS, 0x70);

    // 6. Clock dividers for MCLK/LRCK = 256 (16 kHz -> MCLK 4.096 MHz)
    writeReg(REG_OSR, 0x20);
    writeReg(REG_MAIN_CLK, 0xC1);    // ADC_DIV=1, DLL bypass, double speed off
    writeReg(REG_MASTER_CLK, 0x04);
    writeReg(REG_LRCK_DIVH, 0x01);   // 256 = 0x0100
    writeReg(REG_LRCK_DIVL, 0x00);

    // 7. Serial Data Port: 16-bit I2S TDM mode (4 channels multiplexed on DOUT)
    //    SDP_IF1 = 0x60 -> 16-bit word length, I2S format
    //    SDP_IF2 = 0x02 -> TDM enabled (MIC1, MIC2, MIC3, MIC4 in 4 slots)
    writeReg(REG_SDP_IF1, 0x60);
    writeReg(REG_SDP_IF2, 0x02);

    // 8. Enable all 4 microphone PGAs & analog front-ends
    uint8_t gReg = dbToGainReg(gainDb);
    writeReg(REG_MIC1_GAIN, gReg);
    writeReg(REG_MIC2_GAIN, gReg);
    writeReg(REG_MIC3_GAIN, gReg);
    writeReg(REG_MIC4_GAIN, gReg);

    writeReg(REG_MIC1_PWR, 0x08);
    writeReg(REG_MIC2_PWR, 0x08);
    writeReg(REG_MIC3_PWR, 0x08);
    writeReg(REG_MIC4_PWR, 0x08);
    writeReg(REG_MIC12_PWR, 0x0F);
    writeReg(REG_MIC34_PWR, 0x0F);

    // 9. Turn on all clocks, unmute all 4 ADC channels, start state machine
    writeReg(REG_CLK_OFF, 0x00);
    writeReg(REG_POWER_DOWN, 0x00);
    writeReg(REG_ADC_AUTO, 0x00);
    writeReg(REG_ADC12_MUTE, 0x00);
    writeReg(REG_ADC34_MUTE, 0x00);
    writeReg(REG_ANALOG, 0x43);
    writeReg(REG_RESET, 0x71);
    writeReg(REG_RESET, 0x41);

    delay(20);
    ready_ = true;
    return true;
}

bool Es7210::setMicGainDb(uint8_t gainDb) {
    currentGainDb_ = gainDb;
    uint8_t gReg = dbToGainReg(gainDb);
    bool ok = true;
    ok &= writeReg(REG_MIC1_GAIN, gReg);
    ok &= writeReg(REG_MIC2_GAIN, gReg);
    ok &= writeReg(REG_MIC3_GAIN, gReg);
    ok &= writeReg(REG_MIC4_GAIN, gReg);
    return ok;
}

bool Es7210::setChannelGainDb(uint8_t chIndex0to3, uint8_t gainDb) {
    if (chIndex0to3 > 3) return false;
    return writeReg(static_cast<uint8_t>(REG_MIC1_GAIN + chIndex0to3), dbToGainReg(gainDb));
}

bool Es7210::setMute(bool mute) {
    uint8_t v = mute ? 0x03 : 0x00;
    return writeReg(REG_ADC12_MUTE, v) && writeReg(REG_ADC34_MUTE, v);
}

bool Es7210::enterSleep() {
    if (!ready_) return false;
    writeReg(REG_ADC12_MUTE, 0x03);
    writeReg(REG_ADC34_MUTE, 0x03);
    writeReg(REG_MIC12_PWR, 0xFF);
    writeReg(REG_MIC34_PWR, 0xFF);
    writeReg(REG_ANALOG, 0xFF);
    writeReg(REG_CLK_OFF, 0xFF);
    writeReg(REG_POWER_DOWN, 0x07);
    return true;
}

bool Es7210::wakeUp() {
    return begin(16000, currentGainDb_);
}

}  // namespace xlq::drivers
