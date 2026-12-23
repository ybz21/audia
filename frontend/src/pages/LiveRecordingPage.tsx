import React, { useEffect, useRef, useState } from "react";
import {
  AlignLeft,
  Copy,
  Download,
  ExternalLink,
  FileText,
  List,
  Loader2,
  Mic,
  MonitorSpeaker,
  Square,
  Users,
  X,
} from "lucide-react";
import { SpeakerBadge } from "../components/SpeakerBadge";
import {
  downloadText,
  downsampleTo16kInt16,
  fmtSec,
  fmtSrtTime,
  nowTimestampTitle,
  todayStr,
} from "../lib/api";
import type { IdentifyTarget, RecordingDetail, Segment } from "../types";

interface LiveRecordingPageProps {
  enrolledCount: number;
  onEnrolledCountChange: (count: number) => void;
  onOpenIdentify: (target: IdentifyTarget) => void;
  onOpenRecordingDetail: (recordingId: string) => void;
  onTriggerBackgroundSummary: (recordingId: string, title?: string) => Promise<void>;
  activeSummaryIds: string[];
  onToast: (msg: string) => void;
  wsRef: React.MutableRefObject<WebSocket | null>;
}

export const LiveRecordingPage: React.FC<LiveRecordingPageProps> = ({
  enrolledCount,
  onEnrolledCountChange,
  onOpenIdentify,
  onOpenRecordingDetail,
  onTriggerBackgroundSummary,
  activeSummaryIds,
  onToast,
  wsRef,
}) => {
  const [audioSource, setAudioSource] = useState<"mic" | "meeting">("mic");
  const [isRecording, setIsRecording] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [sessionTitle, setSessionTitle] = useState("");
  const [statusText, setStatusText] = useState(
    "点击开始录音，自动按时间戳保存并实时输出字幕"
  );
  const [viewMode, setViewMode] = useState<"cards" | "srt">("cards");
  const [recordingId, setRecordingId] = useState<string | null>(null);
  const [finalizedId, setFinalizedId] = useState<string | null>(null);
  const [summaryRecommend, setSummaryRecommend] = useState<{
    id: string;
    title: string;
    segmentCount: number;
  } | null>(null);
  const [segments, setSegments] = useState<Segment[]>([]);
  const [srtBlocks, setSrtBlocks] = useState<string[]>([]);

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const listEndRef = useRef<HTMLDivElement | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const systemStreamRef = useRef<MediaStream | null>(null);
  const processorRef = useRef<ScriptProcessorNode | null>(null);
  const timerRef = useRef<number | null>(null);
  const startTsRef = useRef<number>(0);

  useEffect(() => {
    listEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [segments.length, viewMode]);

  useEffect(() => {
    return () => {
      cleanupAudio();
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        try {
          wsRef.current.close();
        } catch {
          // ignore
        }
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const drawIdleWave = () => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const { width, height } = canvas;
    ctx.clearRect(0, 0, width, height);
    ctx.strokeStyle = "#e4e4e7";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(0, height / 2);
    ctx.lineTo(width, height / 2);
    ctx.stroke();
  };

  useEffect(() => {
    drawIdleWave();
  }, []);

  const drawWaveform = (samples: Float32Array) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const { width, height } = canvas;
    ctx.clearRect(0, 0, width, height);
    ctx.strokeStyle = "#dc2626";
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    const step = Math.max(1, Math.floor(samples.length / width));
    for (let x = 0; x < width; x++) {
      const v = samples[x * step] || 0;
      const y = (0.5 - v * 0.45) * height;
      if (x === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.stroke();
  };

  const cleanupAudio = () => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (processorRef.current) {
      try {
        processorRef.current.disconnect();
      } catch {
        // ignore
      }
      processorRef.current = null;
    }
    if (audioCtxRef.current) {
      try {
        audioCtxRef.current.close();
      } catch {
        // ignore
      }
      audioCtxRef.current = null;
    }
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((t) => t.stop());
      mediaStreamRef.current = null;
    }
    if (systemStreamRef.current) {
      systemStreamRef.current.getTracks().forEach((t) => t.stop());
      systemStreamRef.current = null;
    }
    setIsRecording(false);
    drawIdleWave();
  };

  const handleSelectSource = (src: "mic" | "meeting") => {
    if (isRecording) return;
    setAudioSource(src);
    setStatusText(
      src === "meeting"
        ? "会议模式：开始后请在弹窗中选择屏幕或标签页并勾选「共享系统音频」，将同时采集麦克风与系统声音"
        : "点击开始录音，自动按时间戳保存并实时输出字幕"
    );
  };

  const startRecording = async () => {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      onToast("当前环境不支持麦克风录音，请使用 HTTPS 或 localhost 访问");
      return;
    }

    try {
      mediaStreamRef.current = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      onToast("麦克风授权失败：" + (err instanceof Error ? err.message : String(err)));
      return;
    }

    if (audioSource === "meeting") {
      if (!navigator.mediaDevices.getDisplayMedia) {
        cleanupAudio();
        onToast("当前浏览器不支持捕获系统音频，请使用最新版 Chrome 或 Edge");
        return;
      }
      try {
        const sysStream = await navigator.mediaDevices.getDisplayMedia({
          video: true,
          audio: {
            echoCancellation: false,
            noiseSuppression: false,
            autoGainControl: false,
          } as MediaTrackConstraints,
        });
        sysStream.getVideoTracks().forEach((t) => t.stop());
        systemStreamRef.current = sysStream;
        if (!sysStream.getAudioTracks().length) {
          onToast("未勾选「共享系统音频」，本次仅使用麦克风录制");
        }
      } catch (err) {
        cleanupAudio();
        onToast("已取消系统音频授权：" + (err instanceof Error ? err.message : String(err)));
        return;
      }
    }

    const autoTitle = nowTimestampTitle();
    setSessionTitle(autoTitle);
    setSegments([]);
    setSrtBlocks([]);
    setRecordingId(null);
    setFinalizedId(null);
    setSummaryRecommend(null);
    setElapsedSec(0);

    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${window.location.host}/ws/realtime`);
    ws.binaryType = "arraybuffer";
    wsRef.current = ws;

    ws.onopen = () => {
      ws.send(
        JSON.stringify({
          type: "start",
          title: autoTitle,
          recorded_date: todayStr(),
        })
      );

      const AudioContextCtor =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      const ctx = new AudioContextCtor();
      audioCtxRef.current = ctx;

      const mixNode = ctx.createGain();
      if (mediaStreamRef.current) {
        const micSource = ctx.createMediaStreamSource(mediaStreamRef.current);
        micSource.connect(mixNode);
      }

      if (systemStreamRef.current && systemStreamRef.current.getAudioTracks().length > 0) {
        const sysOnlyStream = new MediaStream(systemStreamRef.current.getAudioTracks());
        const sysSource = ctx.createMediaStreamSource(sysOnlyStream);
        const sysGain = ctx.createGain();
        sysGain.gain.value = 1.0;
        sysSource.connect(sysGain);
        sysGain.connect(mixNode);
      }

      const processor = ctx.createScriptProcessor(4096, 1, 1);
      processor.onaudioprocess = (ev) => {
        const input = ev.inputBuffer.getChannelData(0);
        drawWaveform(input);
        if (ws.readyState === WebSocket.OPEN) {
          ws.send(downsampleTo16kInt16(input, ctx.sampleRate).buffer);
        }
      };
      mixNode.connect(processor);
      processor.connect(ctx.destination);
      processorRef.current = processor;

      startTsRef.current = Date.now();
      timerRef.current = window.setInterval(() => {
        setElapsedSec((Date.now() - startTsRef.current) / 1000);
      }, 500);

      setIsRecording(true);
      setStatusText(
        audioSource === "meeting" ? "正在双轨录制（麦克风 + 系统音频）并实时转写" : "正在录制并实时转写"
      );
    };

    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === "started") {
          setRecordingId(msg.recording_id);
          if (typeof msg.enrolled_count === "number") {
            onEnrolledCountChange(msg.enrolled_count);
          }
        } else if (msg.type === "speakers_refreshed") {
          if (typeof msg.enrolled_count === "number") {
            onEnrolledCountChange(msg.enrolled_count);
          }
        } else if (msg.type === "segment" && msg.segment) {
          const seg = msg.segment as Segment;
          setSegments((prev) => [...prev, seg]);
          if (seg.srt_block) {
            setSrtBlocks((prev) => [...prev, seg.srt_block as string]);
          }
        } else if (msg.type === "finalized" && msg.recording) {
          const rec = msg.recording as RecordingDetail;
          const segCount = rec.segments?.length || 0;
          setRecordingId(rec.id);
          setFinalizedId(rec.id);
          setStatusText(`已保存记录「${rec.title}」，共 ${segCount} 条字幕`);
          if (segCount > 0) {
            setSummaryRecommend({ id: rec.id, title: rec.title, segmentCount: segCount });
          }
          onToast("录音已保存");
        } else if (msg.type === "error") {
          onToast("转写异常：" + (msg.message || "未知错误"));
        }
      } catch {
        // ignore parse errors
      }
    };

    ws.onerror = () => {
      onToast("实时转写连接异常，请确认后端服务已启动");
      cleanupAudio();
    };

    ws.onclose = () => {
      cleanupAudio();
    };
  };

  const stopRecording = () => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      setStatusText("正在整理并保存录音...");
      wsRef.current.send(JSON.stringify({ type: "stop" }));
    }
    cleanupAudio();
  };

  const handleCopySrt = () => {
    const txt = srtBlocks.join("\n");
    if (!txt) {
      onToast("暂无可复制的字幕");
      return;
    }
    navigator.clipboard.writeText(txt);
    onToast("已复制 SRT 字幕");
  };

  const handleDownloadSrt = () => {
    if (recordingId) {
      window.open(`/api/recordings/${recordingId}/srt`, "_blank");
    } else if (srtBlocks.length) {
      downloadText(`audia_${sessionTitle || "live"}.srt`, srtBlocks.join("\n"));
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col gap-4">
      {/* Recorder Control Surface */}
      <div className="shrink-0 rounded-xl border border-zinc-200/80 bg-white p-5">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-wrap items-center gap-4">
            {!isRecording ? (
              <button
                type="button"
                onClick={startRecording}
                className="inline-flex items-center gap-2.5 rounded-lg bg-[#dc2626] px-5 py-2.5 text-sm font-medium text-white shadow-sm transition-colors hover:bg-red-700"
              >
                <span className="h-2.5 w-2.5 rounded-full bg-white" />
                <span>开始录音</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={stopRecording}
                className="inline-flex items-center gap-2.5 rounded-lg bg-[#18181b] px-5 py-2.5 text-sm font-medium text-white shadow-sm transition-colors hover:bg-zinc-800"
              >
                <Square className="h-3.5 w-3.5 fill-current text-red-500" />
                <span>停止录音</span>
              </button>
            )}

            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2.5">
                <span className="font-mono text-xl font-semibold tabular-nums tracking-tight text-zinc-900">
                  {fmtSec(elapsedSec)}
                </span>

                <div className="inline-flex rounded-lg border border-zinc-200 bg-[#f6f7f9] p-0.5">
                  <button
                    type="button"
                    disabled={isRecording}
                    onClick={() => handleSelectSource("mic")}
                    className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                      audioSource === "mic"
                        ? "bg-white text-zinc-900 shadow-sm"
                        : "text-zinc-500 hover:text-zinc-800"
                    } disabled:cursor-not-allowed`}
                  >
                    <Mic className="h-3.5 w-3.5" />
                    <span>仅麦克风</span>
                  </button>
                  <button
                    type="button"
                    disabled={isRecording}
                    onClick={() => handleSelectSource("meeting")}
                    className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                      audioSource === "meeting"
                        ? "bg-white text-zinc-900 shadow-sm"
                        : "text-zinc-500 hover:text-zinc-800"
                    } disabled:cursor-not-allowed`}
                  >
                    <MonitorSpeaker className="h-3.5 w-3.5" />
                    <span>会议模式（含系统音频）</span>
                  </button>
                </div>

                {sessionTitle && (
                  <span className="rounded-md border border-zinc-200 bg-zinc-50 px-2 py-0.5 font-mono text-[11px] text-zinc-600">
                    {sessionTitle}
                  </span>
                )}

                <span className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[11px] text-zinc-600">
                  <Users className="h-3 w-3 text-zinc-500" />
                  <span>已建档声纹 {enrolledCount} 人</span>
                </span>
              </div>
              <p className="text-xs text-zinc-500">{statusText}</p>
            </div>
          </div>

          <div className="w-full overflow-hidden rounded-lg border border-zinc-200/80 bg-[#f6f7f9] px-3 py-1.5 lg:w-72 xl:w-80">
            <canvas ref={canvasRef} width={560} height={44} className="block h-11 w-full" />
          </div>
        </div>
      </div>

      {/* Auto-Recommend Summary Banner After Recording Stops */}
      {summaryRecommend && (
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-900/15 bg-white px-5 py-3.5 shadow-[0_1px_2px_rgba(0,0,0,0.03)]">
          <div className="flex items-center gap-3">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#18181b] text-white">
              <AlignLeft className="h-4 w-4" />
            </div>
            <div>
              <div className="text-sm font-semibold text-zinc-900">
                录音已完成，是否立即在后台提取摘要？
              </div>
              <p className="text-xs text-zinc-500">
                「{summaryRecommend.title}」共 {summaryRecommend.segmentCount} 条字幕，后台提取将自动提炼要点、待办、日程与关键节点并同步至「日程与日报」。
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {activeSummaryIds.includes(summaryRecommend.id) ? (
              <span className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-[#f6f7f9] px-3 py-1.5 text-xs font-medium text-zinc-700">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                <span>后台提取中</span>
              </span>
            ) : (
              <button
                type="button"
                onClick={async () => {
                  const target = summaryRecommend;
                  await onTriggerBackgroundSummary(target.id, target.title);
                }}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#18181b] px-3.5 py-1.5 text-xs font-medium text-white transition-colors hover:bg-zinc-800"
              >
                <AlignLeft className="h-3.5 w-3.5" />
                <span>后台提取摘要</span>
              </button>
            )}
            <button
              type="button"
              onClick={() => onOpenRecordingDetail(summaryRecommend.id)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
            >
              <ExternalLink className="h-3.5 w-3.5" />
              <span>查看详情</span>
            </button>
            <button
              type="button"
              onClick={() => setSummaryRecommend(null)}
              className="inline-flex items-center gap-1 rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-500 transition-colors hover:bg-zinc-50 hover:text-zinc-800"
            >
              <X className="h-3.5 w-3.5" />
              <span>暂不</span>
            </button>
          </div>
        </div>
      )}

      {/* Live Transcript Surface */}
      <div className="flex min-h-0 flex-1 flex-col rounded-xl border border-zinc-200/80 bg-white">
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-zinc-100 px-5 py-3.5">
          <div className="flex items-center gap-3">
            <h2 className="text-sm font-semibold text-zinc-900">实时字幕</h2>
            <div className="inline-flex rounded-lg border border-zinc-200 bg-[#f6f7f9] p-0.5">
              <button
                type="button"
                onClick={() => setViewMode("cards")}
                className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                  viewMode === "cards"
                    ? "bg-white text-zinc-900 shadow-sm"
                    : "text-zinc-500 hover:text-zinc-800"
                }`}
              >
                <List className="h-3.5 w-3.5" />
                <span>时间轴</span>
              </button>
              <button
                type="button"
                onClick={() => setViewMode("srt")}
                className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                  viewMode === "srt"
                    ? "bg-white text-zinc-900 shadow-sm"
                    : "text-zinc-500 hover:text-zinc-800"
                }`}
              >
                <FileText className="h-3.5 w-3.5" />
                <span>SRT 原文</span>
              </button>
            </div>
            {segments.length > 0 && (
              <span className="text-xs text-zinc-400">共 {segments.length} 条</span>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleCopySrt}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
            >
              <Copy className="h-3.5 w-3.5" />
              <span>复制 SRT</span>
            </button>
            <button
              type="button"
              disabled={!srtBlocks.length && !recordingId}
              onClick={handleDownloadSrt}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 transition-colors hover:bg-zinc-50 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Download className="h-3.5 w-3.5" />
              <span>导出 .srt</span>
            </button>
            {finalizedId && (
              <button
                type="button"
                onClick={() => onOpenRecordingDetail(finalizedId)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#18181b] px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-zinc-800"
              >
                <ExternalLink className="h-3.5 w-3.5" />
                <span>查看详情</span>
              </button>
            )}
          </div>
        </div>

        <div className="p-5">
          {viewMode === "cards" ? (
            segments.length === 0 ? (
              <div className="flex h-64 flex-col items-center justify-center rounded-lg border border-dashed border-zinc-200 bg-[#f6f7f9]/60 text-center">
                <Mic className="mb-2 h-6 w-6 text-zinc-300" />
                <p className="text-xs text-zinc-500">
                  {isRecording
                    ? "正在监听音频输入，识别到语音后将实时显示字幕..."
                    : "点击上方「开始录音」后，实时转写字幕将显示在此处"}
                </p>
              </div>
            ) : (
              <div className="max-h-[540px] space-y-2.5 overflow-y-auto pr-1">
                {segments.map((seg, idx) => (
                  <div
                    key={`${seg.seq_index}-${idx}`}
                    className="rounded-lg border border-zinc-200/70 bg-white px-4 py-3 transition-colors hover:border-zinc-300"
                  >
                    <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <SpeakerBadge
                          name={seg.speaker_name}
                          color={seg.speaker_color}
                          isSelf={seg.speaker_is_self}
                          onClick={() =>
                            onOpenIdentify({
                              speakerId: seg.speaker_id,
                              currentName: seg.speaker_name,
                              recordingId: recordingId || undefined,
                              isSelf: Boolean(seg.speaker_is_self),
                            })
                          }
                        />
                        <span className="text-[11px] text-zinc-400">
                          {seg.speaker_is_enrolled ? "已匹配声纹" : "待标识"}
                        </span>
                      </div>
                      <span className="font-mono text-[11px] text-zinc-400">
                        #{seg.seq_index} · {fmtSrtTime(seg.start_sec)} --&gt;{" "}
                        {fmtSrtTime(seg.end_sec)}
                      </span>
                    </div>
                    <p className="text-sm leading-relaxed text-zinc-800">{seg.text}</p>
                  </div>
                ))}
                <div ref={listEndRef} />
              </div>
            )
          ) : (
            <pre className="max-h-[540px] min-h-[256px] overflow-auto rounded-lg border border-zinc-200 bg-[#f6f7f9] p-4 font-mono text-xs leading-relaxed text-zinc-800">
              {srtBlocks.length ? srtBlocks.join("\n") : "暂无 SRT 字幕内容"}
            </pre>
          )}
        </div>
      </div>
    </div>
  );
};
