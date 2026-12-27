#include "sd_recorder.h"
#include "board_pins_v3_2.h"
#include <time.h>

namespace xlq::storage {

static constexpr const char* kRecDir      = "/rec";
static constexpr const char* kSyncedIndex = "/rec/.synced.idx";

void SdRecorder::buildWavHeader(uint8_t hdr[44], uint32_t dataBytes) {
    uint32_t riffSize = dataBytes + 36;
    uint32_t sampleRate = 16000;
    uint16_t channels = 1;
    uint16_t bitsPerSample = 16;
    uint32_t byteRate = sampleRate * channels * (bitsPerSample / 8);
    uint16_t blockAlign = channels * (bitsPerSample / 8);

    auto put32 = [](uint8_t* p, uint32_t v) {
        p[0] = v & 0xFF; p[1] = (v >> 8) & 0xFF; p[2] = (v >> 16) & 0xFF; p[3] = (v >> 24) & 0xFF;
    };
    auto put16 = [](uint8_t* p, uint16_t v) {
        p[0] = v & 0xFF; p[1] = (v >> 8) & 0xFF;
    };

    memcpy(hdr + 0, "RIFF", 4);
    put32(hdr + 4, riffSize);
    memcpy(hdr + 8, "WAVEfmt ", 8);
    put32(hdr + 16, 16);
    put16(hdr + 20, 1); // PCM
    put16(hdr + 22, channels);
    put32(hdr + 24, sampleRate);
    put32(hdr + 28, byteRate);
    put16(hdr + 32, blockAlign);
    put16(hdr + 34, bitsPerSample);
    memcpy(hdr + 36, "data", 4);
    put32(hdr + 40, dataBytes);
}

bool SdRecorder::begin(uint64_t& totalMB, uint64_t& freeMB) {
    totalMB = freeMB = 0;
    pinMode(pins::SD_CS, OUTPUT);
    digitalWrite(pins::SD_CS, HIGH);
    spi_.begin(pins::SD_CLK, pins::SD_MISO, pins::SD_MOSI, pins::SD_CS);

    if (!SD.begin(pins::SD_CS, spi_, pins::SD_SPI_HZ, "/sd", 8)) {
        mounted_ = false;
        return false;
    }

    if (SD.cardType() == CARD_NONE) {
        mounted_ = false;
        return false;
    }

    if (!SD.exists(kRecDir)) {
        SD.mkdir(kRecDir);
    }

    mounted_ = true;
    refreshSpace(totalMB, freeMB);
    return true;
}

void SdRecorder::refreshSpace(uint64_t& totalMB, uint64_t& freeMB) {
    if (!mounted_) { totalMB = freeMB = 0; return; }
    uint64_t tot = SD.totalBytes();
    uint64_t used = SD.usedBytes();
    totalMB = tot / (1024ULL * 1024ULL);
    freeMB  = (tot > used) ? ((tot - used) / (1024ULL * 1024ULL)) : 0;
}

String SdRecorder::makeTimestampFilename(String& outDateStr) {
    struct tm tmNow;
    char buf[48];
    if (getLocalTime(&tmNow, 10) && tmNow.tm_year >= 124) {
        snprintf(buf, sizeof(buf), "%04d-%02d-%02d",
                 tmNow.tm_year + 1900, tmNow.tm_mon + 1, tmNow.tm_mday);
        outDateStr = buf;
        snprintf(buf, sizeof(buf), "XLQ_%04d%02d%02d_%02d%02d%02d.wav",
                 tmNow.tm_year + 1900, tmNow.tm_mon + 1, tmNow.tm_mday,
                 tmNow.tm_hour, tmNow.tm_min, tmNow.tm_sec);
        return String(buf);
    }
    // Fallback if offline without NTP sync yet
    outDateStr = "";
    while (true) {
        snprintf(buf, sizeof(buf), "XLQ_REC_%04lu.wav", static_cast<unsigned long>(bootSeq_++));
        String p = String(kRecDir) + "/" + buf;
        if (!SD.exists(p)) return String(buf);
    }
}

bool SdRecorder::startRecording(String& outFileName) {
    if (!mounted_ || fileOpen_) return false;

    String dateStr;
    activeFileName_ = makeTimestampFilename(dateStr);
    activeFullPath_ = String(kRecDir) + "/" + activeFileName_;

    recFile_ = SD.open(activeFullPath_, FILE_WRITE);
    if (!recFile_) return false;

    uint8_t hdr[44];
    buildWavHeader(hdr, 0);
    recFile_.write(hdr, 44);
    recFile_.flush();

    dataBytesWritten_ = 0;
    lastHeaderFlushMs_ = millis();
    fileOpen_ = true;
    outFileName = activeFileName_;
    return true;
}

size_t SdRecorder::writePcmBytes(const uint8_t* data, size_t len) {
    if (!fileOpen_ || !recFile_ || len == 0) return 0;
    size_t written = recFile_.write(data, len);
    dataBytesWritten_ += written;
    return written;
}

void SdRecorder::periodicFlushIfDue() {
    if (!fileOpen_ || !recFile_) return;
    uint32_t now = millis();
    if (now - lastHeaderFlushMs_ < 5000) return;
    lastHeaderFlushMs_ = now;

    // Safely patch RIFF/data sizes in place so even sudden battery removal keeps valid WAV!
    size_t endPos = recFile_.position();
    uint8_t hdr[44];
    buildWavHeader(hdr, dataBytesWritten_);
    recFile_.seek(0);
    recFile_.write(hdr, 44);
    recFile_.seek(endPos);
    recFile_.flush();
}

void SdRecorder::addBookmark(uint32_t elapsedSec) {
    if (!mounted_ || activeFullPath_.isEmpty()) return;
    String markPath = activeFullPath_ + ".marks";
    File f = SD.open(markPath, FILE_APPEND);
    if (f) {
        f.printf("%02lu:%02lu\n", elapsedSec / 60, elapsedSec % 60);
        f.close();
    }
}

bool SdRecorder::stopRecording(String& outCompletedPath) {
    if (!fileOpen_) return false;
    uint8_t hdr[44];
    buildWavHeader(hdr, dataBytesWritten_);
    recFile_.seek(0);
    recFile_.write(hdr, 44);
    recFile_.flush();
    recFile_.close();

    fileOpen_ = false;
    outCompletedPath = activeFullPath_;

    // Discard accidental ultra-short clicks (< 0.5 sec = 16,000 bytes)
    if (dataBytesWritten_ < 16000) {
        SD.remove(activeFullPath_);
        outCompletedPath = "";
    }
    return true;
}

bool SdRecorder::isFileSynced(const String& fileName) {
    if (!SD.exists(kSyncedIndex)) return false;
    File f = SD.open(kSyncedIndex, FILE_READ);
    if (!f) return false;
    bool found = false;
    while (f.available()) {
        String line = f.readStringUntil('\n');
        line.trim();
        if (line == fileName) {
            found = true;
            break;
        }
    }
    f.close();
    return found;
}

bool SdRecorder::markSynced(const String& fileName) {
    if (!mounted_) return false;
    if (isFileSynced(fileName)) return true;
    File f = SD.open(kSyncedIndex, FILE_APPEND);
    if (!f) return false;
    f.println(fileName);
    f.close();
    return true;
}

std::vector<RecordingEntry> SdRecorder::listRecordings() {
    std::vector<RecordingEntry> list;
    if (!mounted_) return list;

    File dir = SD.open(kRecDir);
    if (!dir || !dir.isDirectory()) return list;

    File entry = dir.openNextFile();
    while (entry) {
        if (!entry.isDirectory()) {
            String name = entry.name();
            int slash = name.lastIndexOf('/');
            if (slash >= 0) name = name.substring(slash + 1);
            if (name.endsWith(".wav") && (!fileOpen_ || name != activeFileName_)) {
                RecordingEntry r;
                r.fileName = name;
                r.fullPath = String(kRecDir) + "/" + name;
                r.sizeBytes = entry.size();
                r.durationSec = (r.sizeBytes > 44) ? ((r.sizeBytes - 44) / 32000) : 0;
                // Extract YYYY-MM-DD from XLQ_YYYYMMDD_HHMMSS.wav if present
                if (name.startsWith("XLQ_") && name.length() >= 12 && isDigit(name[4])) {
                    r.recordedDate = name.substring(4, 8) + "-" + name.substring(8, 10) + "-" + name.substring(10, 12);
                }
                r.synced = isFileSynced(name);
                list.push_back(r);
            }
        }
        entry = dir.openNextFile();
    }
    dir.close();
    return list;
}

uint16_t SdRecorder::countPendingUploads() {
    uint16_t cnt = 0;
    for (const auto& r : listRecordings()) {
        if (!r.synced) cnt++;
    }
    return cnt;
}

bool SdRecorder::getNextPending(RecordingEntry& out) {
    for (const auto& r : listRecordings()) {
        if (!r.synced) {
            out = r;
            return true;
        }
    }
    return false;
}

bool SdRecorder::deleteRecording(const String& fileName) {
    if (!mounted_ || fileName.indexOf("..") >= 0 || fileName.indexOf('/') >= 0) return false;
    String p = String(kRecDir) + "/" + fileName;
    SD.remove(p + ".marks");
    return SD.remove(p);
}

}  // namespace xlq::storage
