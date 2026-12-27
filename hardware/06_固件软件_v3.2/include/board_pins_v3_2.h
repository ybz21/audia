#pragma once
/**
 * 心力球 XinLiQiu v3.2 — 100% Netlist-Verified Pin Definitions
 * MCU: ESP32-S3-WROOM-1-N16R8 (LCSC C2913202)
 * PCB: Ø44.0mm 4-Layer (Top / In1 GND / In2 +3V3 / Bottom)
 */

#include <stdint.h>

namespace xlq::pins {

// Shared I2C Bus (R13/R14 5.1k pull-ups -> ES7210 + CST816D + QMI8658A)
constexpr int I2C_SDA         = 8;   // U1 Pin 12
constexpr int I2C_SCL         = 9;   // U1 Pin 17
constexpr uint32_t I2C_FREQ   = 400000;

// I2C Device 7-bit Addresses
constexpr uint8_t ADDR_ES7210       = 0x40; // AD0=GND, AD1=GND
constexpr uint8_t ADDR_CST816D      = 0x15; // T128HC-C16-08-TP touch controller
constexpr uint8_t ADDR_QMI8658A_LO  = 0x6B; // SA0=GND (v3.2 U5 Pin 1 = GND)
constexpr uint8_t ADDR_QMI8658A_HI  = 0x6A; // Fallback probe if SA0=VDD

// 4-Channel Audio ADC: ES7210 (U2, C365743) -> 4x Goertek S08OB381-026 MEMS Mics
constexpr int I2S_MCLK        = 16;  // U1 Pin 9  -> U2 Pin 5
constexpr int I2S_SCLK        = 17;  // U1 Pin 10 -> U2 Pin 9
constexpr int I2S_LRCK        = 18;  // U1 Pin 11 -> U2 Pin 10
constexpr int I2S_DOUT        = 15;  // U1 Pin 8  <- U2 Pin 11 (ADC Data Out)

// 1.28" 240x240 Circular LCD: GC9A01 (J2, T128HC-C16-08-TP) on SPI2_HOST
constexpr int LCD_CS          = 10;  // U1 Pin 18 -> J2 Pin 7
constexpr int LCD_MOSI        = 11;  // U1 Pin 19 -> J2 Pin 9 (LCD_SDA)
constexpr int LCD_SCLK        = 12;  // U1 Pin 20 -> J2 Pin 8 (LCD_SCL)
constexpr int LCD_DC          = 13;  // U1 Pin 21 -> J2 Pin 6
constexpr int LCD_BL          = 14;  // U1 Pin 22 -> Q1 Gate (AO3400A, active HIGH)
constexpr int LCD_RST         = 21;  // U1 Pin 23 -> J2 Pin 10
constexpr uint32_t LCD_SPI_HZ = 80000000; // 80 MHz hardware SPI DMA
constexpr int LCD_WIDTH       = 240;
constexpr int LCD_HEIGHT      = 240;

// Capacitive Touch: CST816D (J2 Pins 13..16)
constexpr int TP_RST          = 4;   // U1 Pin 4  -> J2 Pin 13
constexpr int TP_INT          = 5;   // U1 Pin 5  <- J2 Pin 16 (active LOW)

// 6-Axis IMU: QMI8658A (U5, C46468681)
constexpr int IMU_INT1        = 6;   // U1 Pin 6  <- U5 Pin 4
constexpr int IMU_INT2        = 7;   // U1 Pin 7  <- U5 Pin 9

// MicroSD / TF Card Slot: TF-01A (J4, C91145) on dedicated SPI3_HOST
constexpr int SD_CLK          = 38;  // U1 Pin 31 -> J4 Pin 5
constexpr int SD_MOSI         = 39;  // U1 Pin 32 -> J4 Pin 3 (SD_CMD)
constexpr int SD_MISO         = 40;  // U1 Pin 33 <- J4 Pin 7 (SD_D0)
constexpr int SD_CS           = 41;  // U1 Pin 34 -> J4 Pin 2 (100k pull-up R15)
constexpr uint32_t SD_SPI_HZ  = 20000000;

// Side Power / Record Tactile Button & Battery Monitor
constexpr int BTN_PWR         = 2;   // U1 Pin 38 <- SW1 (active LOW, RTC EXT0 wake)
constexpr int BTN_BOOT        = 0;   // U1 Pin 27 (ESP32-S3 boot strapping pad)
constexpr int BAT_ADC         = 1;   // U1 Pin 39 <- R6(100k)/R7(100k) divider from VBAT
constexpr float BAT_DIV_RATIO = 2.0f;

// Native USB-C (J1, TYPE-C-31-M-12)
constexpr int USB_DM          = 19;  // U1 Pin 13
constexpr int USB_DP          = 20;  // U1 Pin 14

}  // namespace xlq::pins
