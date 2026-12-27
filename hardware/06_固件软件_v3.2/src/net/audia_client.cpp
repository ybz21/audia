#include "audia_client.h"
#include <ArduinoJson.h>
#include <SD.h>
#include <WiFi.h>
#include <mbedtls/base64.h>

namespace xlq::net {

namespace {
bool openConnection(const DeviceConfig& cfg, WiFiClient& plain, WiFiClientSecure& tls, Client*& out) {
    if (cfg.audiaUseTls) {
        if (cfg.audiaInsecureTls) tls.setInsecure();
        tls.setTimeout(8);
        if (!tls.connect(cfg.audiaHost, cfg.audiaPort)) return false;
        out = &tls;
    } else {
        plain.setTimeout(8);
        if (!plain.connect(cfg.audiaHost, cfg.audiaPort)) return false;
        out = &plain;
    }
    return true;
}

int readHttpStatusCode(Client* cli, uint32_t timeoutMs = 8000) {
    uint32_t t0 = millis();
    String statusLine;
    while (millis() - t0 < timeoutMs) {
        if (cli->available()) {
            statusLine = cli->readStringUntil('\n');
            break;
        }
        delay(5);
    }
    statusLine.trim();
    int sp1 = statusLine.indexOf(' ');
    if (sp1 < 0) return -1;
    int sp2 = statusLine.indexOf(' ', sp1 + 1);
    String codeStr = (sp2 > sp1) ? statusLine.substring(sp1 + 1, sp2) : statusLine.substring(sp1 + 1);
    return codeStr.toInt();
}
}  // namespace

bool AudiaClient::checkHealth(const DeviceConfig& cfg) {
    if (WiFi.status() != WL_CONNECTED || strlen(cfg.audiaHost) == 0) return false;

    WiFiClient plain;
    WiFiClientSecure tls;
    Client* cli = nullptr;
    if (!openConnection(cfg, plain, tls, cli)) return false;

    cli->printf("GET /api/health HTTP/1.1\r\n"
                "Host: %s:%u\r\n"
                "User-Agent: XinLiQiu/%s\r\n"
                "Connection: close\r\n\r\n",
                cfg.audiaHost, cfg.audiaPort, XINLIQIU_FW_VER);

    int code = readHttpStatusCode(cli, 4000);
    bool ok = false;
    if (code == 200) {
        // Skip headers
        while (cli->connected() || cli->available()) {
            String line = cli->readStringUntil('\n');
            if (line == "\r" || line.length() == 0) break;
        }
        String body = cli->readString();
        ok = (body.indexOf("\"ok\"") >= 0);
    }
    cli->stop();
    return ok;
}

bool AudiaClient::uploadWavFile(const DeviceConfig& cfg,
                                const String& sdPath,
                                const String& title,
                                const String& recordedDate,
                                ProgressCallback onProgress) {
    if (WiFi.status() != WL_CONNECTED || strlen(cfg.audiaHost) == 0) return false;

    File f = SD.open(sdPath, FILE_READ);
    if (!f || f.size() <= 44) {
        if (f) f.close();
        return false;
    }

    String fileName = sdPath;
    int slash = fileName.lastIndexOf('/');
    if (slash >= 0) fileName = fileName.substring(slash + 1);

    const String boundary = "----XinLiQiuAudiaBoundary7F3A";
    String head;
    head.reserve(512);
    head += "--" + boundary + "\r\n";
    head += "Content-Disposition: form-data; name=\"title\"\r\n\r\n" + title + "\r\n";
    if (!recordedDate.isEmpty()) {
        head += "--" + boundary + "\r\n";
        head += "Content-Disposition: form-data; name=\"recorded_date\"\r\n\r\n" + recordedDate + "\r\n";
    }
    head += "--" + boundary + "\r\n";
    head += "Content-Disposition: form-data; name=\"file\"; filename=\"" + fileName + "\"\r\n";
    head += "Content-Type: audio/wav\r\n\r\n";

    const String tail = "\r\n--" + boundary + "--\r\n";
    size_t fileSize = f.size();
    size_t totalContentLen = head.length() + fileSize + tail.length();

    WiFiClient plain;
    WiFiClientSecure tls;
    Client* cli = nullptr;
    if (!openConnection(cfg, plain, tls, cli)) {
        f.close();
        return false;
    }

    cli->printf("POST /api/recordings/upload HTTP/1.1\r\n"
                "Host: %s:%u\r\n"
                "User-Agent: XinLiQiu/%s\r\n"
                "Content-Type: multipart/form-data; boundary=%s\r\n"
                "Content-Length: %u\r\n"
                "Connection: close\r\n\r\n",
                cfg.audiaHost, cfg.audiaPort, XINLIQIU_FW_VER,
                boundary.c_str(), static_cast<unsigned>(totalContentLen));

    cli->write(reinterpret_cast<const uint8_t*>(head.c_str()), head.length());

    // Stream WAV directly from SD card in 4 KB chunks (zero PSRAM/heap spike!)
    static uint8_t chunkBuf[4096];
    size_t sent = 0;
    uint8_t lastPct = 255;
    bool writeOk = true;

    while (f.available()) {
        size_t n = f.read(chunkBuf, sizeof(chunkBuf));
        if (n == 0) break;
        size_t offset = 0;
        while (offset < n) {
            if (!cli->connected()) { writeOk = false; break; }
            size_t w = cli->write(chunkBuf + offset, n - offset);
            if (w == 0) { delay(5); continue; }
            offset += w;
        }
        if (!writeOk) break;
        sent += n;
        uint8_t pct = static_cast<uint8_t>((sent * 100ULL) / fileSize);
        if (onProgress && pct != lastPct) {
            lastPct = pct;
            onProgress(pct);
        }
        yield();
    }
    f.close();

    if (!writeOk) {
        cli->stop();
        return false;
    }

    cli->write(reinterpret_cast<const uint8_t*>(tail.c_str()), tail.length());
    // Audia runs GPU ASR on upload before responding, so allow generous 90s response wait
    int code = readHttpStatusCode(cli, 90000);
    cli->stop();
    return (code >= 200 && code < 300);
}

// ============================================================================
// AudiaLiveWs — Self-Contained RFC-6455 WebSocket Client for /ws/realtime
// ============================================================================

Client* AudiaLiveWs::activeClient() {
    return useTls_ ? static_cast<Client*>(&tlsClient_) : static_cast<Client*>(&plainClient_);
}

bool AudiaLiveWs::connect(const DeviceConfig& cfg, const String& title, const String& recordedDate) {
    disconnect();
    if (WiFi.status() != WL_CONNECTED || strlen(cfg.audiaHost) == 0) return false;

    useTls_ = cfg.audiaUseTls;
    Client* cli = nullptr;
    if (!openConnection(cfg, plainClient_, tlsClient_, cli)) return false;

    // Generate 16-byte random Sec-WebSocket-Key -> Base64
    uint8_t nonce[16];
    for (int i = 0; i < 16; ++i) nonce[i] = static_cast<uint8_t>(esp_random() & 0xFF);
    unsigned char keyB64[32] = {0};
    size_t outLen = 0;
    mbedtls_base64_encode(keyB64, sizeof(keyB64), &outLen, nonce, sizeof(nonce));

    cli->printf("GET /ws/realtime HTTP/1.1\r\n"
                "Host: %s:%u\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                "Sec-WebSocket-Key: %s\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n",
                cfg.audiaHost, cfg.audiaPort, reinterpret_cast<const char*>(keyB64));

    int code = readHttpStatusCode(cli, 5000);
    if (code != 101) {
        cli->stop();
        return false;
    }
    // Consume remaining upgrade headers
    uint32_t t0 = millis();
    while (millis() - t0 < 2000) {
        if (!cli->available()) { delay(2); continue; }
        String line = cli->readStringUntil('\n');
        if (line == "\r" || line.length() == 0) break;
    }

    connected_ = true;

    // Send Audia RealtimeSession start handshake JSON
    JsonDocument doc;
    doc["type"] = "start";
    doc["title"] = title;
    if (!recordedDate.isEmpty()) doc["recorded_date"] = recordedDate;
    doc["dual_channel"] = false;
    String payload;
    serializeJson(doc, payload);
    if (!sendWsFrame(0x01, reinterpret_cast<const uint8_t*>(payload.c_str()), payload.length())) {
        disconnect();
        return false;
    }
    return true;
}

bool AudiaLiveWs::sendWsFrame(uint8_t opcode, const uint8_t* payload, size_t len) {
    Client* cli = activeClient();
    if (!connected_ || !cli || !cli->connected()) {
        connected_ = false;
        return false;
    }

    // RFC-6455 client->server frames MUST be masked!
    uint8_t header[14];
    size_t hlen = 0;
    header[hlen++] = static_cast<uint8_t>(0x80 | (opcode & 0x0F)); // FIN=1
    if (len < 126) {
        header[hlen++] = static_cast<uint8_t>(0x80 | len);
    } else if (len < 65536) {
        header[hlen++] = static_cast<uint8_t>(0x80 | 126);
        header[hlen++] = static_cast<uint8_t>((len >> 8) & 0xFF);
        header[hlen++] = static_cast<uint8_t>(len & 0xFF);
    } else {
        return false;
    }

    uint8_t mask[4];
    uint32_t r = esp_random();
    mask[0] = r & 0xFF; mask[1] = (r >> 8) & 0xFF; mask[2] = (r >> 16) & 0xFF; mask[3] = (r >> 24) & 0xFF;
    memcpy(header + hlen, mask, 4);
    hlen += 4;

    if (cli->write(header, hlen) != hlen) { connected_ = false; return false; }

    // Mask and transmit payload in 512-byte stack chunks
    uint8_t chunk[512];
    size_t off = 0;
    while (off < len) {
        size_t n = min(sizeof(chunk), len - off);
        for (size_t i = 0; i < n; ++i) {
            chunk[i] = payload[off + i] ^ mask[(off + i) & 3];
        }
        if (cli->write(chunk, n) != n) { connected_ = false; return false; }
        off += n;
    }
    return true;
}

bool AudiaLiveWs::sendPcmFrame(const uint8_t* pcmBytes, size_t len) {
    return sendWsFrame(0x02, pcmBytes, len); // Binary frame: raw 16kHz Int16 mono PCM
}

void AudiaLiveWs::pollIncoming(SubtitleCallback onSubtitle) {
    Client* cli = activeClient();
    if (!connected_ || !cli || !cli->connected()) {
        connected_ = false;
        return;
    }
    while (cli->available() >= 2) {
        uint8_t b0 = cli->read();
        uint8_t b1 = cli->read();
        uint8_t opcode = b0 & 0x0F;
        bool masked = (b1 & 0x80) != 0;
        size_t plen = b1 & 0x7F;
        if (plen == 126) {
            if (cli->available() < 2) break;
            plen = (static_cast<size_t>(cli->read()) << 8) | cli->read();
        } else if (plen == 127) {
            connected_ = false;
            return;
        }

        uint8_t mask[4] = {0};
        if (masked) cli->readBytes(mask, 4);

        if (plen > 4096) {
            // Drain oversized payload safely
            for (size_t i = 0; i < plen; ++i) cli->read();
            continue;
        }
        static uint8_t rxBuf[4097];
        size_t got = cli->readBytes(rxBuf, plen);
        if (masked) {
            for (size_t i = 0; i < got; ++i) rxBuf[i] ^= mask[i & 3];
        }
        rxBuf[got] = '\0';

        if (opcode == 0x09) { // PING -> PONG
            sendWsFrame(0x0A, rxBuf, got);
        } else if (opcode == 0x08) { // CLOSE
            connected_ = false;
            cli->stop();
            return;
        } else if (opcode == 0x01 && onSubtitle) { // Text JSON event from Audia
            JsonDocument doc;
            if (deserializeJson(doc, rxBuf, got) == DeserializationError::Ok) {
                const char* spk = doc["speaker_label"] | "";
                const char* txt = doc["text"] | "";
                if (strlen(txt) > 0) {
                    onSubtitle(spk, txt);
                }
            }
        }
    }
}

void AudiaLiveWs::disconnect() {
    if (connected_) {
        const char* stopJson = "{\"type\":\"stop\"}";
        sendWsFrame(0x01, reinterpret_cast<const uint8_t*>(stopJson), strlen(stopJson));
        delay(80);
        sendWsFrame(0x08, nullptr, 0); // Close frame
    }
    connected_ = false;
    tlsClient_.stop();
    plainClient_.stop();
}

}  // namespace xlq::net
