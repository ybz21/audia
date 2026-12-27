#pragma once
/**
 * 声记 Audia Native Backend Client (HTTPS Batch Upload + WSS /ws/realtime Live Stream)
 * Strictly matches ybz21/audia app/main.py & app/realtime.py protocols.
 */

#include <stdint.h>
#include <functional>
#include <Arduino.h>
#include <WiFiClient.h>
#include <WiFiClientSecure.h>
#include "app_config.h"

namespace xlq::net {

using ProgressCallback = std::function<void(uint8_t pct)>;
using SubtitleCallback = std::function<void(const char* speaker, const char* text)>;

class AudiaClient {
public:
    static bool checkHealth(const DeviceConfig& cfg);

    static bool uploadWavFile(const DeviceConfig& cfg,
                              const String& sdPath,
                              const String& title,
                              const String& recordedDate,
                              ProgressCallback onProgress = nullptr);
};

/**
 * Lightweight RFC-6455 WebSocket client for Audia /ws/realtime over TLS or plain TCP.
 * Avoids third-party library conflicts while natively supporting Audia's self-signed HTTPS cert.
 */
class AudiaLiveWs {
public:
    bool connect(const DeviceConfig& cfg, const String& title, const String& recordedDate);
    bool sendPcmFrame(const uint8_t* pcmBytes, size_t len);
    void pollIncoming(SubtitleCallback onSubtitle = nullptr);
    void disconnect();
    bool isConnected() const { return connected_; }

private:
    bool sendWsFrame(uint8_t opcode, const uint8_t* payload, size_t len);
    Client* activeClient();

    WiFiClient plainClient_;
    WiFiClientSecure tlsClient_;
    bool useTls_ = true;
    bool connected_ = false;
};

}  // namespace xlq::net
