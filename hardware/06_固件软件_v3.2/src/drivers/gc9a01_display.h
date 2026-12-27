#pragma once
/**
 * GC9A01 240x240 Circular LCD Driver (SPI2_HOST 80MHz DMA + PSRAM RGB565 Framebuffer)
 * Matches T128HC-C16-08-TP on XinLiQiu v3.2 (Q1 AO3400A backlight PWM on GPIO14).
 */

#include <stdint.h>
#include <stddef.h>
#include <SPI.h>

namespace xlq::drivers {

// Clean Commercial Monochrome + Audia Accent RGB565 Palette (Zero purple glow)
namespace color {
constexpr uint16_t BG_DARK      = 0x0841; // #0B0C0E Deep obsidian
constexpr uint16_t CARD_DARK    = 0x18E3; // #181A1F Subtle card surface
constexpr uint16_t BORDER_DARK  = 0x31A6; // #32353B Hairline border
constexpr uint16_t TEXT_WHITE   = 0xFFFF; // #FFFFFF Primary crisp white
constexpr uint16_t TEXT_MUTED   = 0x9CD3; // #9CA3AF Secondary muted slate
constexpr uint16_t TEXT_DIM     = 0x5AEB; // #5B6068 Subtle hint
constexpr uint16_t REC_RED      = 0xD944; // #DC2626 Audia recording red
constexpr uint16_t REC_RED_DIM  = 0x60A1; // #601414 Subtle red ring bg
constexpr uint16_t OK_GREEN     = 0x168E; // #10B981 Emerald online / pass
constexpr uint16_t WARN_AMBER   = 0xF4E0; // #F59E0B Amber caution
constexpr uint16_t SYNC_BLUE    = 0x34BF; // #3B82F6 Sync progress accent
}  // namespace color

class Gc9a01Display {
public:
    static constexpr int W = 240;
    static constexpr int H = 240;

    bool begin();
    void setBrightness(uint8_t pct);
    void sleep(bool enable);
    void flush(); // Pushes 240x240 RGB565 PSRAM buffer to GC9A01 over 80MHz SPI DMA

    // Drawing primitives (all operate on PSRAM framebuffer, zero flicker!)
    void clear(uint16_t rgb565 = color::BG_DARK);
    void drawPixel(int x, int y, uint16_t rgb565);
    void drawHLine(int x, int y, int w, uint16_t rgb565);
    void drawVLine(int x, int y, int h, uint16_t rgb565);
    void drawLine(int x0, int y0, int x1, int y1, uint16_t rgb565);
    void fillRect(int x, int y, int w, int h, uint16_t rgb565);
    void drawRect(int x, int y, int w, int h, uint16_t rgb565);
    void fillCircle(int cx, int cy, int r, uint16_t rgb565);
    void drawCircle(int cx, int cy, int r, uint16_t rgb565);
    void fillRoundRect(int x, int y, int w, int h, int r, uint16_t rgb565);
    void drawRoundRect(int x, int y, int w, int h, int r, uint16_t rgb565);

    // Circular UI arc (angleDeg: 0 = 12 o'clock, clockwise positive!)
    void drawArcRing(int cx, int cy, int rInner, int rOuter,
                     float startDeg, float endDeg, uint16_t rgb565);

    // Crisp scaled 5x7 ASCII text
    void drawText(int x, int y, const char* text, uint16_t fg, uint8_t scale = 1);
    void drawTextCentered(int cx, int y, const char* text, uint16_t fg, uint8_t scale = 1);

    static uint16_t rgb(uint8_t r, uint8_t g, uint8_t b);

private:
    void writeCmd(uint8_t cmd);
    void writeData(uint8_t data);
    void writeDataBuf(const uint8_t* data, size_t len);
    void setWindow(uint16_t x0, uint16_t y0, uint16_t x1, uint16_t y1);
    void initPanelSequence();
    void drawChar(int x, int y, char c, uint16_t fg, uint8_t scale);

    SPIClass spi_{FSPI};
    uint16_t* fb_ = nullptr; // 240 * 240 * 2 = 115,200 bytes in PSRAM (byte-swapped ready for SPI)
    bool ready_ = false;
    uint8_t currentBri_ = 75;
};

}  // namespace xlq::drivers
