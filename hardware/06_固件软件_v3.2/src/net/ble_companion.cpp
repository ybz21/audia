#include "ble_companion.h"
#include <ArduinoJson.h>
#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>
#include <BLE2902.h>

namespace xlq::net {

namespace {
constexpr const char* kServiceUuid  = "6E400001-B5A3-F393-E0A9-E50E24DCCA9E"; // Nordic UART-style control
constexpr const char* kCharCmdUuid  = "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"; // Write: CMD or JSON config
constexpr const char* kCharStatUuid = "6E400003-B5A3-F393-E0A9-E50E24DCCA9E"; // Notify: status JSON

BLECharacteristic* gStatChar = nullptr;
BLECharacteristic* gBatChar  = nullptr;
volatile bool gClientConnected = false;

class ServerCbs : public BLEServerCallbacks {
    void onConnect(BLEServer*) override { gClientConnected = true; }
    void onDisconnect(BLEServer* srv) override {
        gClientConnected = false;
        srv->startAdvertising();
    }
};

class CmdCbs : public BLECharacteristicCallbacks {
public:
    explicit CmdCbs(BleCompanion::CommandCallback cb) : cb_(cb) {}
    void onWrite(BLECharacteristic* ch) override {
        std::string v = ch->getValue();
        if (!v.empty() && cb_) {
            cb_(String(v.c_str()));
        }
    }
private:
    BleCompanion::CommandCallback cb_;
};
}  // namespace

void BleCompanion::begin(DeviceConfig* cfg, RuntimeState* state, CommandCallback onCommand) {
    cfg_ = cfg;
    state_ = state;
    onCommand_ = onCommand;
    if (!cfg_->enableBle) return;

    BLEDevice::init(cfg_->deviceName);
    BLEServer* srv = BLEDevice::createServer();
    srv->setCallbacks(new ServerCbs());

    // 1. XinLiQiu Control & Provisioning Service
    BLEService* ctrlSvc = srv->createService(kServiceUuid);
    BLECharacteristic* cmdChar = ctrlSvc->createCharacteristic(
        kCharCmdUuid, BLECharacteristic::PROPERTY_WRITE | BLECharacteristic::PROPERTY_WRITE_NR);
    cmdChar->setCallbacks(new CmdCbs(onCommand_));

    gStatChar = ctrlSvc->createCharacteristic(
        kCharStatUuid, BLECharacteristic::PROPERTY_READ | BLECharacteristic::PROPERTY_NOTIFY);
    gStatChar->addDescriptor(new BLE2902());
    ctrlSvc->start();

    // 2. Standard BLE Battery Service (0x180F / 0x2A19)
    BLEService* batSvc = srv->createService(BLEUUID((uint16_t)0x180F));
    gBatChar = batSvc->createCharacteristic(
        BLEUUID((uint16_t)0x2A19), BLECharacteristic::PROPERTY_READ | BLECharacteristic::PROPERTY_NOTIFY);
    gBatChar->addDescriptor(new BLE2902());
    batSvc->start();

    BLEAdvertising* adv = BLEDevice::getAdvertising();
    adv->addServiceUUID(kServiceUuid);
    adv->addServiceUUID(BLEUUID((uint16_t)0x180F));
    adv->setScanResponse(true);
    BLEDevice::startAdvertising();
    started_ = true;
}

void BleCompanion::updateTelemetry() {
    if (!started_ || !gClientConnected || !state_) return;
    uint32_t now = millis();
    if (now - lastNotifyMs_ < 2000) return;
    lastNotifyMs_ = now;

    if (gBatChar) {
        uint8_t bat = state_->batteryPct;
        gBatChar->setValue(&bat, 1);
        gBatChar->notify();
    }
    if (gStatChar) {
        JsonDocument doc;
        doc["rec"] = state_->isRecording;
        doc["sec"] = state_->recElapsedSec;
        doc["bat"] = state_->batteryPct;
        doc["audia"] = state_->audiaOnline;
        doc["pend"] = state_->pendingUploads;
        String s;
        serializeJson(doc, s);
        gStatChar->setValue(s.c_str());
        gStatChar->notify();
    }
}

}  // namespace xlq::net
