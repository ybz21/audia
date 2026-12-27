#include "cst816d_touch.h"
#include <Arduino.h>

namespace xlq::drivers {

volatile bool Cst816dTouch::irqFlag_ = false;

void IRAM_ATTR Cst816dTouch::onInterrupt() {
    irqFlag_ = true;
}

bool Cst816dTouch::writeReg(uint8_t reg, uint8_t val) {
    wire_.beginTransmission(addr_);
    wire_.write(reg);
    wire_.write(val);
    return wire_.endTransmission() == 0;
}

bool Cst816dTouch::readRegs(uint8_t reg, uint8_t* buf, size_t len) {
    wire_.beginTransmission(addr_);
    wire_.write(reg);
    if (wire_.endTransmission(false) != 0) return false;
    if (wire_.requestFrom(addr_, static_cast<uint8_t>(len)) != len) return false;
    for (size_t i = 0; i < len; ++i) buf[i] = wire_.read();
    return true;
}

bool Cst816dTouch::probe() {
    uint8_t chipId = 0;
    if (!readRegs(0xA7, &chipId, 1)) return false;
    // CST816D = 0xB6, CST816S = 0xB4, CST816T = 0xB5
    return chipId != 0x00 && chipId != 0xFF;
}

bool Cst816dTouch::begin() {
    pinMode(pinRst_, OUTPUT);
    pinMode(pinInt_, INPUT_PULLUP);

    // Hardware reset pulse
    digitalWrite(pinRst_, LOW);
    delay(10);
    digitalWrite(pinRst_, HIGH);
    delay(60);

    ready_ = probe();
    if (!ready_) return false;

    // Disable auto-sleep while awake so I2C polling & gestures never miss
    writeReg(0xFE, 0xFF);
    // Enable IRQ pulse on touch & gesture (0x41 = EnTouch | EnChange)
    writeReg(0xFA, 0x71);
    // Enable double-click & long-press motion mask
    writeReg(0xEC, 0x05);

    irqFlag_ = false;
    attachInterrupt(digitalPinToInterrupt(pinInt_), onInterrupt, FALLING);
    return true;
}

bool Cst816dTouch::poll(TouchEvent& out) {
    out = TouchEvent{};
    if (!ready_) return false;
    if (!irqFlag_ && digitalRead(pinInt_) == HIGH) return false;
    irqFlag_ = false;

    uint8_t buf[6] = {0};
    if (!readRegs(0x01, buf, 6)) return false;

    uint8_t gest = buf[0];
    uint8_t pts  = buf[1] & 0x0F;
    int16_t x    = ((buf[2] & 0x0F) << 8) | buf[3];
    int16_t y    = ((buf[4] & 0x0F) << 8) | buf[5];

    if (gest == 0 && pts == 0) return false;

    // Debounce repeated gesture frames
    uint32_t now = millis();
    if (gest != 0 && (now - lastEventMs_ < 160)) {
        return false;
    }
    if (gest != 0) lastEventMs_ = now;

    out.valid = true;
    out.gesture = static_cast<TouchGesture>(gest);
    out.points = pts;
    out.x = constrain(x, (int16_t)0, (int16_t)239);
    out.y = constrain(y, (int16_t)0, (int16_t)239);
    return true;
}

void Cst816dTouch::sleep() {
    if (!ready_) return;
    writeReg(0xE5, 0x03); // Deep sleep mode (requires RST pulse to wake)
}

void Cst816dTouch::wake() {
    digitalWrite(pinRst_, LOW);
    delay(8);
    digitalWrite(pinRst_, HIGH);
    delay(50);
    if (ready_) writeReg(0xFE, 0xFF);
}

}  // namespace xlq::drivers
