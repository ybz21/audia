#pragma once
/**
 * QST QMI8658A 6-Axis IMU Driver (I2C 0x6B / 0x6A auto-probe)
 * Provides Pitch/Roll tilt, Raise-to-Wake, Face-Down Sleep, and Double-Tap Shock detection.
 */

#include <stdint.h>
#include <Wire.h>

namespace xlq::drivers {

struct ImuSample {
    float ax = 0, ay = 0, az = 1.0f; // g
    float gx = 0, gy = 0, gz = 0;    // deg/s
    float pitchDeg = 0;
    float rollDeg  = 0;
    bool raiseToWakeTriggered = false;
    bool faceDown             = false;
    bool doubleTapTriggered   = false;
};

class Qmi8658aImu {
public:
    explicit Qmi8658aImu(TwoWire& wire) : wire_(wire) {}

    bool begin();
    bool update(ImuSample& out);
    bool isReady() const { return ready_; }
    uint8_t address() const { return addr_; }

private:
    bool probeAddr(uint8_t addr);
    bool writeReg(uint8_t reg, uint8_t val);
    bool readRegs(uint8_t reg, uint8_t* buf, size_t len);

    TwoWire& wire_;
    uint8_t addr_ = 0x6B;
    bool ready_ = false;

    // Raise-to-wake & double-tap state
    bool wasTiltedDown_ = false;
    uint32_t lastWakeMs_ = 0;
    uint32_t lastTapMs_ = 0;
    uint32_t tapLockoutMs_ = 0;
    float prevMag_ = 1.0f;
};

}  // namespace xlq::drivers
