#include "gc9a01_display.h"
#include "board_pins_v3_2.h"
#include <Arduino.h>
#include <esp_heap_caps.h>
#include <math.h>
#include <string.h>

namespace xlq::drivers {

namespace {
constexpr uint8_t BL_LEDC_CH   = 0;
constexpr uint32_t BL_LEDC_HZ  = 20000;
constexpr uint8_t BL_LEDC_BITS = 8;

inline uint16_t swap16(uint16_t v) {
    return static_cast<uint16_t>((v >> 8) | (v << 8));
}

// Compact 5x7 ASCII font (0x20..0x7E, 95 glyphs)
static const uint8_t kFont5x7[95][5] = {
    {0x00,0x00,0x00,0x00,0x00},{0x00,0x00,0x5F,0x00,0x00},{0x00,0x07,0x00,0x07,0x00},
    {0x14,0x7F,0x14,0x7F,0x14},{0x24,0x2A,0x7F,0x2A,0x12},{0x23,0x13,0x08,0x64,0x62},
    {0x36,0x49,0x55,0x22,0x50},{0x00,0x05,0x03,0x00,0x00},{0x00,0x1C,0x22,0x41,0x00},
    {0x00,0x41,0x22,0x1C,0x00},{0x14,0x08,0x3E,0x08,0x14},{0x08,0x08,0x3E,0x08,0x08},
    {0x00,0x50,0x30,0x00,0x00},{0x08,0x08,0x08,0x08,0x08},{0x00,0x60,0x60,0x00,0x00},
    {0x20,0x10,0x08,0x04,0x02},{0x3E,0x51,0x49,0x45,0x3E},{0x00,0x42,0x7F,0x40,0x00},
    {0x42,0x61,0x51,0x49,0x46},{0x21,0x41,0x45,0x4B,0x31},{0x18,0x14,0x12,0x7F,0x10},
    {0x27,0x45,0x45,0x45,0x39},{0x3C,0x4A,0x49,0x49,0x30},{0x01,0x71,0x09,0x05,0x03},
    {0x36,0x49,0x49,0x49,0x36},{0x06,0x49,0x49,0x29,0x1E},{0x00,0x36,0x36,0x00,0x00},
    {0x00,0x56,0x36,0x00,0x00},{0x08,0x14,0x22,0x41,0x00},{0x14,0x14,0x14,0x14,0x14},
    {0x00,0x41,0x22,0x14,0x08},{0x02,0x01,0x51,0x09,0x06},{0x32,0x49,0x79,0x41,0x3E},
    {0x7E,0x11,0x11,0x11,0x7E},{0x7F,0x49,0x49,0x49,0x36},{0x3E,0x41,0x41,0x41,0x22},
    {0x7F,0x41,0x41,0x22,0x1C},{0x7F,0x49,0x49,0x49,0x41},{0x7F,0x09,0x09,0x09,0x01},
    {0x3E,0x41,0x49,0x49,0x7A},{0x7F,0x08,0x08,0x08,0x7F},{0x00,0x41,0x7F,0x41,0x00},
    {0x20,0x40,0x41,0x3F,0x01},{0x7F,0x08,0x14,0x22,0x41},{0x7F,0x40,0x40,0x40,0x40},
    {0x7F,0x02,0x0C,0x02,0x7F},{0x7F,0x04,0x08,0x10,0x7F},{0x3E,0x41,0x41,0x41,0x3E},
    {0x7F,0x09,0x09,0x09,0x06},{0x3E,0x41,0x51,0x21,0x5E},{0x7F,0x09,0x19,0x29,0x46},
    {0x46,0x49,0x49,0x49,0x31},{0x01,0x01,0x7F,0x01,0x01},{0x3F,0x40,0x40,0x40,0x3F},
    {0x1F,0x20,0x40,0x20,0x1F},{0x3F,0x40,0x38,0x40,0x3F},{0x63,0x14,0x08,0x14,0x63},
    {0x07,0x08,0x70,0x08,0x07},{0x61,0x51,0x49,0x45,0x43},{0x00,0x7F,0x41,0x41,0x00},
    {0x02,0x04,0x08,0x10,0x20},{0x00,0x41,0x41,0x7F,0x00},{0x04,0x02,0x01,0x02,0x04},
    {0x40,0x40,0x40,0x40,0x40},{0x00,0x01,0x02,0x04,0x00},{0x20,0x54,0x54,0x54,0x78},
    {0x7F,0x48,0x44,0x44,0x38},{0x38,0x44,0x44,0x44,0x20},{0x38,0x44,0x44,0x48,0x7F},
    {0x38,0x54,0x54,0x54,0x18},{0x08,0x7E,0x09,0x01,0x02},{0x0C,0x52,0x52,0x52,0x3E},
    {0x7F,0x08,0x04,0x04,0x78},{0x00,0x44,0x7D,0x40,0x00},{0x20,0x40,0x44,0x3D,0x00},
    {0x7F,0x10,0x28,0x44,0x00},{0x00,0x41,0x7F,0x40,0x00},{0x7C,0x04,0x18,0x04,0x78},
    {0x7C,0x08,0x04,0x04,0x78},{0x38,0x44,0x44,0x44,0x38},{0x7C,0x14,0x14,0x14,0x08},
    {0x08,0x14,0x14,0x18,0x7C},{0x7C,0x08,0x04,0x04,0x08},{0x48,0x54,0x54,0x54,0x20},
    {0x04,0x3F,0x44,0x40,0x20},{0x3C,0x40,0x40,0x20,0x7C},{0x1C,0x20,0x40,0x20,0x1C},
    {0x3C,0x40,0x30,0x40,0x3C},{0x44,0x28,0x10,0x28,0x44},{0x0C,0x50,0x50,0x50,0x3C},
    {0x44,0x64,0x54,0x4C,0x44},{0x00,0x08,0x36,0x41,0x00},{0x00,0x00,0x7F,0x00,0x00},
    {0x00,0x41,0x36,0x08,0x00},{0x08,0x04,0x08,0x10,0x08}
};
}  // namespace

uint16_t Gc9a01Display::rgb(uint8_t r, uint8_t g, uint8_t b) {
    return static_cast<uint16_t>(((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3));
}

void Gc9a01Display::writeCmd(uint8_t cmd) {
    digitalWrite(pins::LCD_DC, LOW);
    digitalWrite(pins::LCD_CS, LOW);
    spi_.transfer(cmd);
    digitalWrite(pins::LCD_CS, HIGH);
}

void Gc9a01Display::writeData(uint8_t data) {
    digitalWrite(pins::LCD_DC, HIGH);
    digitalWrite(pins::LCD_CS, LOW);
    spi_.transfer(data);
    digitalWrite(pins::LCD_CS, HIGH);
}

void Gc9a01Display::writeDataBuf(const uint8_t* data, size_t len) {
    digitalWrite(pins::LCD_DC, HIGH);
    digitalWrite(pins::LCD_CS, LOW);
    spi_.writeBytes(data, len);
    digitalWrite(pins::LCD_CS, HIGH);
}

bool Gc9a01Display::begin() {
    pinMode(pins::LCD_CS, OUTPUT);
    pinMode(pins::LCD_DC, OUTPUT);
    pinMode(pins::LCD_RST, OUTPUT);
    digitalWrite(pins::LCD_CS, HIGH);
    digitalWrite(pins::LCD_DC, HIGH);

    // Backlight PWM via Q1 (AO3400A, active HIGH)
    ledcSetup(BL_LEDC_CH, BL_LEDC_HZ, BL_LEDC_BITS);
    ledcAttachPin(pins::LCD_BL, BL_LEDC_CH);
    ledcWrite(BL_LEDC_CH, 0);

    // Allocate 115.2 KB full framebuffer in PSRAM (fallback to internal heap)
    fb_ = static_cast<uint16_t*>(heap_caps_malloc(W * H * sizeof(uint16_t), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    if (!fb_) {
        fb_ = static_cast<uint16_t*>(malloc(W * H * sizeof(uint16_t)));
    }
    if (!fb_) return false;

    spi_.begin(pins::LCD_SCLK, -1, pins::LCD_MOSI, pins::LCD_CS);
    spi_.beginTransaction(SPISettings(pins::LCD_SPI_HZ, MSBFIRST, SPI_MODE0));

    // Hardware reset
    digitalWrite(pins::LCD_RST, HIGH); delay(10);
    digitalWrite(pins::LCD_RST, LOW);  delay(20);
    digitalWrite(pins::LCD_RST, HIGH); delay(120);

    initPanelSequence();
    clear(color::BG_DARK);
    flush();

    ready_ = true;
    setBrightness(currentBri_);
    return true;
}

void Gc9a01Display::initPanelSequence() {
    // Standard GC9A01 1.28" 240x240 IPS circular panel initialization (T128HC-C16-08-TP)
    writeCmd(0xEF);
    writeCmd(0xEB); writeData(0x14);
    writeCmd(0xFE);
    writeCmd(0xEF);
    writeCmd(0xEB); writeData(0x14);
    writeCmd(0x84); writeData(0x40);
    writeCmd(0x85); writeData(0xFF);
    writeCmd(0x86); writeData(0xFF);
    writeCmd(0x87); writeData(0xFF);
    writeCmd(0x88); writeData(0x0A);
    writeCmd(0x89); writeData(0x21);
    writeCmd(0x8A); writeData(0x00);
    writeCmd(0x8B); writeData(0x80);
    writeCmd(0x8C); writeData(0x01);
    writeCmd(0x8D); writeData(0x01);
    writeCmd(0x8E); writeData(0xFF);
    writeCmd(0x8F); writeData(0xFF);

    writeCmd(0xB6); writeData(0x00); writeData(0x20);
    writeCmd(0x36); writeData(0x08); // RGB/BGR order (0x08 standard for GC9A01)
    writeCmd(0x3A); writeData(0x05); // 16-bit RGB565

    writeCmd(0x90); writeData(0x08); writeData(0x08); writeData(0x08); writeData(0x08);
    writeCmd(0xBD); writeData(0x06);
    writeCmd(0xBC); writeData(0x00);
    writeCmd(0xFF); writeData(0x60); writeData(0x01); writeData(0x04);
    writeCmd(0xC3); writeData(0x13);
    writeCmd(0xC4); writeData(0x13);
    writeCmd(0xC9); writeData(0x22);
    writeCmd(0xBE); writeData(0x11);
    writeCmd(0xE1); writeData(0x10); writeData(0x0E);
    writeCmd(0xDF); writeData(0x21); writeData(0x0C); writeData(0x02);

    const uint8_t f0[] = {0x45,0x09,0x08,0x08,0x26,0x2A};
    const uint8_t f1[] = {0x43,0x70,0x72,0x36,0x37,0x6F};
    const uint8_t f2[] = {0x45,0x09,0x08,0x08,0x26,0x2A};
    const uint8_t f3[] = {0x43,0x70,0x72,0x36,0x37,0x6F};
    writeCmd(0xF0); writeDataBuf(f0, sizeof(f0));
    writeCmd(0xF1); writeDataBuf(f1, sizeof(f1));
    writeCmd(0xF2); writeDataBuf(f2, sizeof(f2));
    writeCmd(0xF3); writeDataBuf(f3, sizeof(f3));

    writeCmd(0xED); writeData(0x1B); writeData(0x0B);
    writeCmd(0xAE); writeData(0x77);
    writeCmd(0xCD); writeData(0x63);
    writeCmd(0x70); { const uint8_t b[] = {0x07,0x07,0x04,0x0E,0x0F,0x09,0x07,0x08,0x03}; writeDataBuf(b, sizeof(b)); }
    writeCmd(0xE8); writeData(0x34);
    writeCmd(0x62); { const uint8_t b[] = {0x18,0x0D,0x71,0xED,0x70,0x70,0x18,0x0F,0x71,0xEF,0x70,0x70}; writeDataBuf(b, sizeof(b)); }
    writeCmd(0x63); { const uint8_t b[] = {0x18,0x11,0x71,0xF1,0x70,0x70,0x18,0x13,0x71,0xF3,0x70,0x70}; writeDataBuf(b, sizeof(b)); }
    writeCmd(0x64); { const uint8_t b[] = {0x28,0x29,0xF1,0x01,0xF1,0x00,0x07}; writeDataBuf(b, sizeof(b)); }
    writeCmd(0x66); { const uint8_t b[] = {0x3C,0x00,0xCD,0x67,0x45,0x45,0x10,0x00,0x00,0x00}; writeDataBuf(b, sizeof(b)); }
    writeCmd(0x67); { const uint8_t b[] = {0x00,0x3C,0x00,0x00,0x00,0x01,0x54,0x10,0x32,0x98}; writeDataBuf(b, sizeof(b)); }
    writeCmd(0x74); { const uint8_t b[] = {0x10,0x85,0x80,0x00,0x00,0x4E,0x00}; writeDataBuf(b, sizeof(b)); }
    writeCmd(0x98); writeData(0x3E); writeData(0x07);

    writeCmd(0x35); // TE on
    writeCmd(0x21); // Display inversion ON (IPS standard)
    writeCmd(0x11); // Sleep out
    delay(120);
    writeCmd(0x29); // Display ON
    delay(20);
}

void Gc9a01Display::setWindow(uint16_t x0, uint16_t y0, uint16_t x1, uint16_t y1) {
    uint8_t col[4] = {uint8_t(x0 >> 8), uint8_t(x0 & 0xFF), uint8_t(x1 >> 8), uint8_t(x1 & 0xFF)};
    uint8_t row[4] = {uint8_t(y0 >> 8), uint8_t(y0 & 0xFF), uint8_t(y1 >> 8), uint8_t(y1 & 0xFF)};
    writeCmd(0x2A); writeDataBuf(col, 4);
    writeCmd(0x2B); writeDataBuf(row, 4);
    writeCmd(0x2C);
}

void Gc9a01Display::flush() {
    if (!fb_) return;
    setWindow(0, 0, W - 1, H - 1);
    digitalWrite(pins::LCD_DC, HIGH);
    digitalWrite(pins::LCD_CS, LOW);
    const uint8_t* ptr = reinterpret_cast<const uint8_t*>(fb_);
    size_t remaining = W * H * 2;
    while (remaining > 0) {
        size_t chunk = (remaining > 16384) ? 16384 : remaining;
        spi_.writeBytes(ptr, chunk);
        ptr += chunk;
        remaining -= chunk;
    }
    digitalWrite(pins::LCD_CS, HIGH);
}

void Gc9a01Display::setBrightness(uint8_t pct) {
    currentBri_ = constrain(pct, (uint8_t)0, (uint8_t)100);
    // Perceptual gamma-ish curve for smooth low-end dimming
    uint32_t duty = (static_cast<uint32_t>(currentBri_) * currentBri_ * 255) / 10000;
    if (currentBri_ > 0 && duty < 6) duty = 6;
    ledcWrite(BL_LEDC_CH, duty);
}

void Gc9a01Display::sleep(bool enable) {
    if (!ready_) return;
    if (enable) {
        ledcWrite(BL_LEDC_CH, 0);
        writeCmd(0x28);
        writeCmd(0x10);
        delay(5);
    } else {
        writeCmd(0x11);
        delay(120);
        writeCmd(0x29);
        setBrightness(currentBri_);
    }
}

void Gc9a01Display::clear(uint16_t rgb565) {
    if (!fb_) return;
    uint16_t s = swap16(rgb565);
    for (int i = 0; i < W * H; ++i) fb_[i] = s;
}

void Gc9a01Display::drawPixel(int x, int y, uint16_t rgb565) {
    if (!fb_ || x < 0 || x >= W || y < 0 || y >= H) return;
    fb_[y * W + x] = swap16(rgb565);
}

void Gc9a01Display::drawHLine(int x, int y, int w, uint16_t rgb565) {
    if (!fb_ || y < 0 || y >= H || w <= 0) return;
    int x0 = max(0, x);
    int x1 = min(W, x + w);
    uint16_t s = swap16(rgb565);
    uint16_t* row = fb_ + y * W;
    for (int i = x0; i < x1; ++i) row[i] = s;
}

void Gc9a01Display::drawVLine(int x, int y, int h, uint16_t rgb565) {
    if (!fb_ || x < 0 || x >= W || h <= 0) return;
    int y0 = max(0, y);
    int y1 = min(H, y + h);
    uint16_t s = swap16(rgb565);
    for (int j = y0; j < y1; ++j) fb_[j * W + x] = s;
}

void Gc9a01Display::drawLine(int x0, int y0, int x1, int y1, uint16_t rgb565) {
    int dx = abs(x1 - x0), sx = x0 < x1 ? 1 : -1;
    int dy = -abs(y1 - y0), sy = y0 < y1 ? 1 : -1;
    int err = dx + dy;
    while (true) {
        drawPixel(x0, y0, rgb565);
        if (x0 == x1 && y0 == y1) break;
        int e2 = 2 * err;
        if (e2 >= dy) { err += dy; x0 += sx; }
        if (e2 <= dx) { err += dx; y0 += sy; }
    }
}

void Gc9a01Display::fillRect(int x, int y, int w, int h, uint16_t rgb565) {
    for (int j = 0; j < h; ++j) drawHLine(x, y + j, w, rgb565);
}

void Gc9a01Display::drawRect(int x, int y, int w, int h, uint16_t rgb565) {
    drawHLine(x, y, w, rgb565);
    drawHLine(x, y + h - 1, w, rgb565);
    drawVLine(x, y, h, rgb565);
    drawVLine(x + w - 1, y, h, rgb565);
}

void Gc9a01Display::fillCircle(int cx, int cy, int r, uint16_t rgb565) {
    if (r <= 0) return;
    int r2 = r * r;
    for (int dy = -r; dy <= r; ++dy) {
        int dx = static_cast<int>(sqrtf(static_cast<float>(r2 - dy * dy)));
        drawHLine(cx - dx, cy + dy, 2 * dx + 1, rgb565);
    }
}

void Gc9a01Display::drawCircle(int cx, int cy, int r, uint16_t rgb565) {
    int x = r, y = 0, err = 1 - r;
    while (x >= y) {
        drawPixel(cx + x, cy + y, rgb565); drawPixel(cx + y, cy + x, rgb565);
        drawPixel(cx - y, cy + x, rgb565); drawPixel(cx - x, cy + y, rgb565);
        drawPixel(cx - x, cy - y, rgb565); drawPixel(cx - y, cy - x, rgb565);
        drawPixel(cx + y, cy - x, rgb565); drawPixel(cx + x, cy - y, rgb565);
        ++y;
        if (err < 0) err += 2 * y + 1;
        else { --x; err += 2 * (y - x + 1); }
    }
}

void Gc9a01Display::fillRoundRect(int x, int y, int w, int h, int r, uint16_t rgb565) {
    r = min(r, min(w / 2, h / 2));
    fillRect(x + r, y, w - 2 * r, h, rgb565);
    fillRect(x, y + r, r, h - 2 * r, rgb565);
    fillRect(x + w - r, y + r, r, h - 2 * r, rgb565);
    for (int dy = 0; dy <= r; ++dy) {
        int dx = static_cast<int>(sqrtf(static_cast<float>(r * r - dy * dy)));
        drawHLine(x + r - dx, y + r - dy, dx, rgb565);
        drawHLine(x + w - r,  y + r - dy, dx, rgb565);
        drawHLine(x + r - dx, y + h - 1 - r + dy, dx, rgb565);
        drawHLine(x + w - r,  y + h - 1 - r + dy, dx, rgb565);
    }
}

void Gc9a01Display::drawRoundRect(int x, int y, int w, int h, int r, uint16_t rgb565) {
    r = min(r, min(w / 2, h / 2));
    drawHLine(x + r, y, w - 2 * r, rgb565);
    drawHLine(x + r, y + h - 1, w - 2 * r, rgb565);
    drawVLine(x, y + r, h - 2 * r, rgb565);
    drawVLine(x + w - 1, y + r, h - 2 * r, rgb565);
    int cx1 = x + r, cx2 = x + w - 1 - r;
    int cy1 = y + r, cy2 = y + h - 1 - r;
    int px = r, py = 0, err = 1 - r;
    while (px >= py) {
        drawPixel(cx1 - px, cy1 - py, rgb565); drawPixel(cx1 - py, cy1 - px, rgb565);
        drawPixel(cx2 + px, cy1 - py, rgb565); drawPixel(cx2 + py, cy1 - px, rgb565);
        drawPixel(cx1 - px, cy2 + py, rgb565); drawPixel(cx1 - py, cy2 + px, rgb565);
        drawPixel(cx2 + px, cy2 + py, rgb565); drawPixel(cx2 + py, cy2 + px, rgb565);
        ++py;
        if (err < 0) err += 2 * py + 1;
        else { --px; err += 2 * (py - px + 1); }
    }
}

void Gc9a01Display::drawArcRing(int cx, int cy, int rInner, int rOuter,
                                float startDeg, float endDeg, uint16_t rgb565) {
    if (!fb_ || endDeg <= startDeg) return;
    int rIn2 = rInner * rInner;
    int rOut2 = rOuter * rOuter;
    int x0 = max(0, cx - rOuter), x1 = min(W - 1, cx + rOuter);
    int y0 = max(0, cy - rOuter), y1 = min(H - 1, cy + rOuter);
    uint16_t s = swap16(rgb565);
    float span = endDeg - startDeg;
    bool full = span >= 359.5f;

    for (int y = y0; y <= y1; ++y) {
        int dy = y - cy;
        int dy2 = dy * dy;
        for (int x = x0; x <= x1; ++x) {
            int dx = x - cx;
            int d2 = dx * dx + dy2;
            if (d2 < rIn2 || d2 > rOut2) continue;
            if (!full) {
                // Angle 0 at 12 o'clock, clockwise positive [0..360)
                float deg = atan2f(static_cast<float>(dx), static_cast<float>(-dy)) * 57.29578f;
                if (deg < 0.0f) deg += 360.0f;
                float rel = deg - fmodf(startDeg + 3600.0f, 360.0f);
                if (rel < 0.0f) rel += 360.0f;
                if (rel > span) continue;
            }
            fb_[y * W + x] = s;
        }
    }
}

void Gc9a01Display::drawChar(int x, int y, char c, uint16_t fg, uint8_t scale) {
    if (c < 0x20 || c > 0x7E) c = '?';
    const uint8_t* glyph = kFont5x7[c - 0x20];
    for (int col = 0; col < 5; ++col) {
        uint8_t bits = glyph[col];
        for (int row = 0; row < 7; ++row) {
            if (bits & (1 << row)) {
                if (scale == 1) drawPixel(x + col, y + row, fg);
                else fillRect(x + col * scale, y + row * scale, scale, scale, fg);
            }
        }
    }
}

void Gc9a01Display::drawText(int x, int y, const char* text, uint16_t fg, uint8_t scale) {
    if (!text) return;
    int step = 6 * scale;
    while (*text) {
        drawChar(x, y, *text++, fg, scale);
        x += step;
    }
}

void Gc9a01Display::drawTextCentered(int cx, int y, const char* text, uint16_t fg, uint8_t scale) {
    if (!text) return;
    int len = static_cast<int>(strlen(text));
    int totalW = len * 6 * scale - scale;
    drawText(cx - totalW / 2, y, text, fg, scale);
}

}  // namespace xlq::drivers
