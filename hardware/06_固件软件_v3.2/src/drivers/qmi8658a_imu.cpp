#include "qmi8658a_imu.h"
#include "board_pins_v3_2.h"
#include <Arduino.h>
#include <math.h>

namespace xlq::drivers {

namespace {
constexpr uint8_t REG_WHO_AM_I = 0x00; // Expected 0x05
constexpr uint8_t REG_CTRL1    = 0x02;
constexpr uint8_t REG_CTRL2    = 0x03; // Accel config
constexpr uint8_t REG_CTRL3    = 0x04; // Gyro config
constexpr uint8_t REG_CTRL5    = 0x06; // LPF config
constexpr uint8_t REG_CTRL7    = 0x08; // Sensor enable
constexpr uint8_t REG_AX_L     = 0x35; // 12 bytes: AX..GZ
constexpr uint8_t REG_RESET    = 0x60;

constexpr float ACCEL_4G_LSB  = 8192.0f;  // ±4g -> 8192 LSB/g
constexpr float GYRO_512_LSB  = 64.0f;    // ±512 dps -> 64 LSB/dps
}  // namespace

bool Qmi8658aImu::writeReg(uint8_t reg, uint8_t val) {
    wire_.beginTransmission(addr_);
    wire_.write(reg);
    wire_.write(val);
    return wire_.endTransmission() == 0;
}

bool Qmi8658aImu::readRegs(uint8_t reg, uint8_t* buf, size_t len) {
    wire_.beginTransmission(addr_);
    wire_.write(reg);
    if (wire_.endTransmission(false) != 0) return false;
    if (wire_.requestFrom(addr_, static_cast<uint8_t>(len)) != len) return false;
    for (size_t i = 0; i < len; ++i) buf[i] = wire_.read();
    return true;
}

bool Qmi8658aImu::probeAddr(uint8_t addr) {
    addr_ = addr;
    uint8_t who = 0;
    if (!readRegs(REG_WHO_AM_I, &who, 1)) return false;
    return who == 0x05;
}

bool Qmi8658aImu::begin() {
    if (!probeAddr(pins::ADDR_QMI8658A_LO) && !probeAddr(pins::ADDR_QMI8658A_HI)) {
        ready_ = false;
        return false;
    }

    // Soft reset
    writeReg(REG_RESET, 0xB0);
    delay(15);

    // CTRL1: Address auto-increment (bit 6 = 1), little-endian
    writeReg(REG_CTRL1, 0x40);
    // CTRL2: Accel ±4g (0x10) | ODR 125Hz (0x06) -> 0x16
    writeReg(REG_CTRL2, 0x16);
    // CTRL3: Gyro ±512dps (0x50) | ODR 125Hz (0x06) -> 0x56
    writeReg(REG_CTRL3, 0x56);
    // CTRL5: Enable low-pass filter on accel & gyro
    writeReg(REG_CTRL5, 0x11);
    // CTRL7: Enable Accel (bit 0) + Gyro (bit 1)
    writeReg(REG_CTRL7, 0x03);

    ready_ = true;
    return true;
}

bool Qmi8658aImu::update(ImuSample& out) {
    out = ImuSample{};
    if (!ready_) return false;

    uint8_t raw[12] = {0};
    if (!readRegs(REG_AX_L, raw, 12)) return false;

    auto i16 = [&](int idx) -> int16_t {
        return static_cast<int16_t>((raw[idx + 1] << 8) | raw[idx]);
    };

    out.ax = i16(0) / ACCEL_4G_LSB;
    out.ay = i16(2) / ACCEL_4G_LSB;
    out.az = i16(4) / ACCEL_4G_LSB;
    out.gx = i16(6) / GYRO_512_LSB;
    out.gy = i16(8) / GYRO_512_LSB;
    out.gz = i16(10) / GYRO_512_LSB;

    out.pitchDeg = atan2f(out.ax, sqrtf(out.ay * out.ay + out.az * out.az)) * 57.29578f;
    out.rollDeg  = atan2f(out.ay, sqrtf(out.ax * out.ax + out.az * out.az)) * 57.29578f;
    out.faceDown = (out.az < -0.78f);

    uint32_t now = millis();

    // 1. Raise-to-Wake: transition from vertical/clipped (az < 0.45) to viewing angle (az > 0.72)
    if (out.az < 0.42f) {
        wasTiltedDown_ = true;
    } else if (wasTiltedDown_ && out.az > 0.72f && fabsf(out.pitchDeg) < 42.0f && fabsf(out.rollDeg) < 42.0f) {
        wasTiltedDown_ = false;
        if (now - lastWakeMs_ > 1500) {
            out.raiseToWakeTriggered = true;
            lastWakeMs_ = now;
        }
    }

    // 2. Double-Tap Shock Detection (high-pass jerk > 0.85g twice within 140..500 ms)
    float mag = sqrtf(out.ax * out.ax + out.ay * out.ay + out.az * out.az);
    float jerk = fabsf(mag - prevMag_);
    prevMag_ = mag;

    if (jerk > 0.85f && now > tapLockoutMs_) {
        if (lastTapMs_ > 0 && (now - lastTapMs_) >= 130 && (now - lastTapMs_) <= 480) {
            out.doubleTapTriggered = true;
            lastTapMs_ = 0;
            tapLockoutMs_ = now + 900;
        } else {
            lastTapMs_ = now;
            tapLockoutMs_ = now + 90;
        }
    }

    return true;
}

}  // namespace xlq::drivers
