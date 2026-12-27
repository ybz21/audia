#pragma once
/**
 * TF-01A MicroSD Fail-Safe WAV Recorder & Pending-Sync Queue
 * Uses dedicated SPI3_HOST (GPIO38/39/40/41) so LCD DMA never contends with SD writes.
 */

#include <stdint.h>
#include <vector>
#include <Arduino.h>
#include <SPI.h>
#include <SD.h>

namespace xlq::storage {

struct RecordingEntry {
    String fileName;    // e.g. "XLQ_20261227_195500.wav"
    String fullPath;    // e.g. "/rec/XLQ_20261227_195500.wav"
    String recordedDate;// e.g. "2026-12-27"
    uint32_t sizeBytes = 0;
    uint32_t durationSec = 0;
    bool synced = false;
};

class SdRecorder {
public:
    bool begin(uint64_t& totalMB, uint64_t& freeMB);
    bool isMounted() const { return mounted_; }
    void refreshSpace(uint64_t& totalMB, uint64_t& freeMB);

    bool startRecording(String& outFileName);
    size_t writePcmBytes(const uint8_t* data, size_t len);
    void periodicFlushIfDue(); // Flushes data & patches WAV header every 5s (power-loss safe!)
    void addBookmark(uint32_t elapsedSec);
    bool stopRecording(String& outCompletedPath);
    bool isRecording() const { return fileOpen_; }

    // Upload queue management
    std::vector<RecordingEntry> listRecordings();
    uint16_t countPendingUploads();
    bool getNextPending(RecordingEntry& out);
    bool markSynced(const String& fileName);
    bool deleteRecording(const String& fileName);

private:
    static void buildWavHeader(uint8_t hdr[44], uint32_t dataBytes);
    bool isFileSynced(const String& fileName);
    String makeTimestampFilename(String& outDateStr);

    SPIClass spi_{HSPI}; // SPI3_HOST on ESP32-S3
    bool mounted_ = false;
    bool fileOpen_ = false;
    File recFile_;
    String activeFileName_;
    String activeFullPath_;
    uint32_t dataBytesWritten_ = 0;
    uint32_t lastHeaderFlushMs_ = 0;
    uint32_t bootSeq_ = 1;
};

}  // namespace xlq::storage
