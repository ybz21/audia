// VoxLog macOS Native System Audio Capture Helper (ScreenCaptureKit / CoreAudio Tap Bridge)
// Build on macOS 13+:
//   swiftc -O -framework ScreenCaptureKit -framework CoreMedia -framework AVFoundation \
//       desktop_capture/macos_helper/VoxLogAudioTap.swift \
//       -o desktop_capture/macos_helper/voxlog-audio-tap
//
// Usage:
//   ./voxlog-audio-tap --sample-rate 16000                      # Whole system audio -> stdout s16le PCM
//   ./voxlog-audio-tap --sample-rate 16000 --app com.tencent.meeting
//   ./voxlog-audio-tap --list-apps

import AVFoundation
import CoreMedia
import Foundation
import ScreenCaptureKit

@available(macOS 13.0, *)
final class AudioStreamOutput: NSObject, SCStreamOutput {
    private let targetSampleRate: Double

    init(targetSampleRate: Double) {
        self.targetSampleRate = targetSampleRate
    }

    func stream(
        _ stream: SCStream,
        didOutputSampleBuffer sampleBuffer: CMSampleBuffer,
        of outputType: SCStreamOutputType
    ) {
        guard outputType == .audio, sampleBuffer.isValid else { return }
        guard let formatDesc = CMSampleBufferGetFormatDescription(sampleBuffer),
              let asbdPtr = CMAudioFormatDescriptionGetStreamBasicDescription(formatDesc) else {
            return
        }
        let asbd = asbdPtr.pointee
        let numSamples = CMSampleBufferGetNumSamples(sampleBuffer)
        guard numSamples > 0 else { return }

        var blockBuffer: CMBlockBuffer?
        var audioBufferList = AudioBufferList(
            mNumberBuffers: 1,
            mBuffers: AudioBuffer(mNumberChannels: 1, mDataByteSize: 0, mData: nil)
        )
        let status = CMSampleBufferGetAudioBufferListWithRetainedBlockBuffer(
            sampleBuffer,
            bufferListSizeNeededOut: nil,
            bufferListOut: &audioBufferList,
            bufferListSize: MemoryLayout<AudioBufferList>.size,
            blockBufferAllocator: nil,
            blockBufferMemoryAllocator: nil,
            flags: 0,
            blockBufferOut: &blockBuffer
        )
        guard status == noErr, let rawPtr = audioBufferList.mBuffers.mData else { return }

        let byteCount = Int(audioBufferList.mBuffers.mDataByteSize)
        let channels = max(1, Int(asbd.mChannelsPerFrame))
        let isFloat = (asbd.mFormatFlags & kAudioFormatFlagIsFloat) != 0

        var mono = [Float](repeating: 0, count: numSamples)
        if isFloat {
            let floatCount = byteCount / MemoryLayout<Float>.size
            let floats = rawPtr.bindMemory(to: Float.self, capacity: floatCount)
            if (asbd.mFormatFlags & kAudioFormatFlagIsNonInterleaved) != 0 {
                let count = min(numSamples, floatCount)
                for i in 0..<count {
                    mono[i] = floats[i]
                }
            } else {
                let frames = min(numSamples, floatCount / channels)
                for i in 0..<frames {
                    var sum: Float = 0
                    for c in 0..<channels {
                        sum += floats[i * channels + c]
                    }
                    mono[i] = sum / Float(channels)
                }
            }
        } else {
            let intCount = byteCount / MemoryLayout<Int16>.size
            let ints = rawPtr.bindMemory(to: Int16.self, capacity: intCount)
            let frames = min(numSamples, intCount / channels)
            for i in 0..<frames {
                var sum: Float = 0
                for c in 0..<channels {
                    sum += Float(ints[i * channels + c]) / 32768.0
                }
                mono[i] = sum / Float(channels)
            }
        }

        // Resample linearly if ScreenCaptureKit delivered a different rate
        let srcRate = asbd.mSampleRate > 0 ? asbd.mSampleRate : targetSampleRate
        var outSamples: [Int16]
        if abs(srcRate - targetSampleRate) > 1.0 && mono.count > 1 {
            let outLen = max(1, Int(round(Double(mono.count) * targetSampleRate / srcRate)))
            outSamples = [Int16](repeating: 0, count: outLen)
            let ratio = Double(mono.count - 1) / Double(max(1, outLen - 1))
            for i in 0..<outLen {
                let pos = Double(i) * ratio
                let idx = Int(pos)
                let frac = Float(pos - Double(idx))
                let s0 = mono[min(idx, mono.count - 1)]
                let s1 = mono[min(idx + 1, mono.count - 1)]
                let val = max(-1.0, min(1.0, s0 + (s1 - s0) * frac))
                outSamples[i] = Int16(val * 32767.0)
            }
        } else {
            outSamples = mono.map { s in
                let clamped = max(-1.0, min(1.0, s))
                return Int16(clamped * 32767.0)
            }
        }

        outSamples.withUnsafeBytes { rawBuf in
            if let base = rawBuf.baseAddress {
                FileHandle.standardOutput.write(Data(bytes: base, count: rawBuf.count))
            }
        }
    }
}

@available(macOS 13.0, *)
func runMain() async throws {
    let args = CommandLine.arguments
    var sampleRate: Double = 16000
    var appFilter: String? = nil
    var listApps = false

    var i = 1
    while i < args.count {
        switch args[i] {
        case "--sample-rate":
            if i + 1 < args.count, let v = Double(args[i + 1]) {
                sampleRate = v
                i += 1
            }
        case "--app":
            if i + 1 < args.count {
                appFilter = args[i + 1]
                i += 1
            }
        case "--list-apps":
            listApps = true
        default:
            break
        }
        i += 1
    }

    let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)

    if listApps {
        for app in content.applications {
            FileHandle.standardError.write(
                Data("\(app.bundleIdentifier)\t\(app.applicationName)\tpid=\(app.processID)\n".utf8)
            )
        }
        return
    }

    guard let display = content.displays.first else {
        throw NSError(domain: "VoxLogAudioTap", code: 1, userInfo: [NSLocalizedDescriptionKey: "No display found"])
    }

    let filter: SCContentFilter
    if let target = appFilter?.lowercased() {
        let matched = content.applications.filter {
            $0.bundleIdentifier.lowercased().contains(target)
                || $0.applicationName.lowercased().contains(target)
        }
        if matched.isEmpty {
            FileHandle.standardError.write(
                Data("[VoxLogAudioTap] Warning: app '\(appFilter!)' not found, capturing whole system audio\n".utf8)
            )
            filter = SCContentFilter(display: display, excludingApplications: [], exceptingWindows: [])
        } else {
            filter = SCContentFilter(display: display, including: matched, exceptingWindows: [])
        }
    } else {
        filter = SCContentFilter(display: display, excludingApplications: [], exceptingWindows: [])
    }

    let config = SCStreamConfiguration()
    config.capturesAudio = true
    config.excludesCurrentProcessAudio = true
    config.sampleRate = Int(sampleRate)
    config.channelCount = 1
    // Minimize video overhead since we only consume audio
    config.width = 2
    config.height = 2
    config.minimumFrameInterval = CMTime(value: 1, timescale: 1)

    let output = AudioStreamOutput(targetSampleRate: sampleRate)
    let stream = SCStream(filter: filter, configuration: config, delegate: nil)
    let queue = DispatchQueue(label: "voxlog.audio.tap")
    try stream.addStreamOutput(output, type: .audio, sampleHandlerQueue: queue)
    try await stream.startCapture()

    // Keep running until SIGINT / SIGTERM
    await withCheckedContinuation { (_: CheckedContinuation<Void, Never>) in
        signal(SIGINT) { _ in exit(0) }
        signal(SIGTERM) { _ in exit(0) }
    }
}

if #available(macOS 13.0, *) {
    let semaphore = DispatchSemaphore(value: 0)
    Task {
        do {
            try await runMain()
        } catch {
            FileHandle.standardError.write(Data("[VoxLogAudioTap] Error: \(error)\n".utf8))
            exit(1)
        }
        semaphore.signal()
    }
    semaphore.wait()
} else {
    FileHandle.standardError.write(Data("VoxLogAudioTap requires macOS 13.0+\n".utf8))
    exit(1)
}
