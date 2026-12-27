#pragma once
/**
 * Hynitron CST816D Capacitive Touch Driver (T128HC-C16-08-TP, I2C 0x15)
 */

#include <stdint.h>
#include <Wire.h>

namespace xlq::drivers {

enum class TouchGesture : uint8_t {
    NONE        = 0x00,
    SWIPE_UP    = 0x01,
    SWIPE_DOWN  = 0x02,
    SWIPE_LEFT  = 0x03,
    SWIPE_RIGHT = 0x04,
    SINGLE_TAP  = 0x05,
    DOUBLE_TAP  = 0x0B,
    LONG_PRESS  = 0x0C,
};

struct TouchEvent {
    bool valid = false;
    TouchGesture gesture = TouchGesture::NONE;
    uint8_t points = 0;
    int16_t x = 120;
    int16_t y = 120;
};

class Cst816dTouch {
public:
    Cst816dTouch(TwoWire& wire, int pinRst, int pinInt, uint8_t addr = 0x15)
        : wire_(wire), pinRst_(pinRst), pinInt_(pinInt), addr_(addr) {}

    bool begin();
    bool probe();
    bool poll(TouchEvent& out);
    void sleep();
    void wake();
    bool isReady() const { return ready_; }

private:
    static void IRAM_ATTR onInterrupt();
    bool writeReg(uint8_t reg, uint8_t val);
    bool readRegs(uint8_t reg, uint8_t* buf, size_t len);

    TwoWire& wire_;
    int pinRst_;
    int pinInt_;
    uint8_t addr_;
    bool ready_ = false;
    uint32_t lastEventMs_ = 0;
    static volatile bool irqFlag_;
};

}  // namespace xlq::drivers
