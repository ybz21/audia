import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlignLeft,
  Calendar,
  CalendarClock,
  Check,
  Clock,
  Copy,
  Download,
  FileAudio,
  FileText,
  Flag,
  List,
  Loader2,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  Repeat,
  RotateCcw,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { SpeakerBadge } from "../components/SpeakerBadge";
import { api, fmtSec, fmtSrtTime, nowTimestampTitle, todayStr } from "../lib/api";
import type {
  AudioCitation,
  ClipJumpTarget,
  IdentifyTarget,
  RecordingActionItem,
  RecordingDetail,
  RecordingSummary,
  SummaryPointItem,
} from "../types";

interface RecordingsPageProps {
  initialSelectedId: string | null;
  pendingClipJump: ClipJumpTarget | null;
  onConsumeClipJump: () => void;
  refreshSignal: number;
  activeSummaryIds: string[];
  onTriggerBackgroundSummary: (recordingId: string, title?: string) => Promise<void>;
  onOpenIdentify: (target: IdentifyTarget) => void;
  onGoReportForDate: (date: string) => void;
  onToast: (msg: string) => void;
}

interface ActiveClipRange {
  startSec: number;
  endSec: number;
  cite: AudioCitation;
  loop: boolean;
}

export const RecordingsPage: React.FC<RecordingsPageProps> = ({
  initialSelectedId,
  pendingClipJump,
  onConsumeClipJump,
  refreshSignal,
  activeSummaryIds,
  onTriggerBackgroundSummary,
  onOpenIdentify,
  onGoReportForDate,
  onToast,
}) => {
  const [recordings, setRecordings] = useState<RecordingSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(initialSelectedId);
  const [detail, setDetail] = useState<RecordingDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [viewMode, setViewMode] = useState<"cards" | "srt">("cards");
  const [currentTime, setCurrentTime] = useState(0);
  const [isAudioPlaying, setIsAudioPlaying] = useState(false);
  const [activeClipRange, setActiveClipRange] = useState<ActiveClipRange | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [uploadStatus, setUploadStatus] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [dismissedRecommendIds, setDismissedRecommendIds] = useState<Record<string, boolean>>({});
  const [editingRecId, setEditingRecId] = useState<string | null>(null);
  const [editingLocation, setEditingLocation] = useState<"list" | "detail" | null>(null);
  const [editingTitle, setEditingTitle] = useState("");
  const [savingTitle, setSavingTitle] = useState(false);
  const [addingTodoIdx, setAddingTodoIdx] = useState<number | null>(null);
  const [highlightedSeq, setHighlightedSeq] = useState<number | null>(null);
  const [activeCiteQuote, setActiveCiteQuote] = useState<AudioCitation | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const snippetAudioRef = useRef<HTMLAudioElement | null>(null);
  const activeClipRangeRef = useRef<ActiveClipRange | null>(null);

  useEffect(() => {
    activeClipRangeRef.current = activeClipRange;
  }, [activeClipRange]);

  const loadList = useCallback(async () => {
    try {
      const data = await api<{ recordings: RecordingSummary[] }>("/api/recordings");
      const list = data.recordings || [];
      setRecordings(list);
      setSelectedId((prev) => {
        if (prev && list.some((r) => r.id === prev)) return prev;
        return list.length > 0 ? list[0].id : null;
      });
    } catch (err) {
      onToast("加载录音列表失败：" + (err instanceof Error ? err.message : String(err)));
    }
  }, [onToast]);

  const loadDetail = useCallback(
    async (recId: string) => {
      setLoadingDetail(true);
      try {
        const rec = await api<RecordingDetail>(`/api/recordings/${recId}`);
        setDetail((prev) => {
          // Reset playback states only when switching to a different recording
          if (!prev || prev.id !== rec.id) {
            setCurrentTime(0);
            setActiveCiteQuote(null);
            setActiveClipRange(null);
            setHighlightedSeq(null);
          }
          return rec;
        });
      } catch (err) {
        onToast("加载录音详情失败：" + (err instanceof Error ? err.message : String(err)));
      } finally {
        setLoadingDetail(false);
      }
    },
    [onToast]
  );

  // High-precision boundary watcher for bounded citation clip playback
  useEffect(() => {
    if (!activeClipRange || !isAudioPlaying) return;
    const timer = window.setInterval(() => {
      const player = audioRef.current;
      const range = activeClipRangeRef.current;
      if (!player || !range || player.paused) return;
      const t = player.currentTime;
      setCurrentTime(t);
      if (t >= range.endSec) {
        if (range.loop) {
          player.currentTime = range.startSec;
          player.play().catch(() => {});
        } else {
          player.pause();
          player.currentTime = range.endSec;
          setCurrentTime(range.endSec);
          setIsAudioPlaying(false);
        }
      }
    }, 60);
    return () => window.clearInterval(timer);
  }, [activeClipRange, isAudioPlaying]);

  // Handle deep-link clip jump from Schedule / Report page
  useEffect(() => {
    if (!pendingClipJump || !detail || detail.id !== pendingClipJump.recordingId) return;
    if (pendingClipJump.startSec !== undefined) {
      const startSec = Math.max(0, pendingClipJump.startSec);
      const endSec =
        pendingClipJump.endSec !== undefined && pendingClipJump.endSec > startSec
          ? pendingClipJump.endSec
          : Math.min(detail.duration_sec || startSec + 8, startSec + 8);
      const matchedSeg = detail.segments?.find(
        (s) => Math.abs(s.start_sec - startSec) < 0.8
      );
      const cite: AudioCitation = {
        seq_index: matchedSeg?.seq_index || 0,
        start_sec: startSec,
        end_sec: endSec,
        speaker_name: matchedSeg?.speaker_name || "原声",
        quote: pendingClipJump.quote || matchedSeg?.text || "",
      };
      setActiveClipRange({ startSec, endSec, cite, loop: false });
      setActiveCiteQuote(cite);
      if (matchedSeg) setHighlightedSeq(matchedSeg.seq_index);
      const player = audioRef.current;
      if (player) {
        const startPlay = () => {
          player.currentTime = startSec;
          player.play().catch(() => {});
        };
        if (player.readyState >= 1) startPlay();
        else player.addEventListener("loadedmetadata", startPlay, { once: true });
      }
    }
    onConsumeClipJump();
  }, [pendingClipJump, detail, onConsumeClipJump]);

  useEffect(() => {
    if (initialSelectedId) {
      setSelectedId(initialSelectedId);
    }
  }, [initialSelectedId]);

  useEffect(() => {
    loadList();
  }, [loadList, refreshSignal]);

  useEffect(() => {
    if (selectedId) {
      loadDetail(selectedId);
    } else {
      setDetail(null);
    }
  }, [selectedId, loadDetail, refreshSignal]);

  const handleUploadFile = async (file: File) => {
    setUploading(true);
    setUploadStatus(`正在转写音频「${file.name}」，请稍候...`);
    const fd = new FormData();
    fd.append("file", file);
    fd.append("title", `${nowTimestampTitle()} ${file.name.replace(/\.[^.]+$/, "")}`);
    fd.append("recorded_date", todayStr());
    try {
      const rec = await api<RecordingDetail>("/api/recordings/upload", {
        method: "POST",
        body: fd,
      });
      setUploadStatus(
        `转写完成：共 ${rec.segments?.length || 0} 条字幕，识别 ${rec.speakers?.length || 0} 位说话人`
      );
      await loadList();
      setSelectedId(rec.id);
      setDetail(rec);
      onToast("音频转写完成");
    } catch (err) {
      setUploadStatus(`处理失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setUploading(false);
    }
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    const file = e.dataTransfer.files?.[0];
    if (file) handleUploadFile(file);
  };

  const handleSeek = (sec: number, keepClipRange = false) => {
    if (!keepClipRange) {
      setActiveClipRange(null);
    }
    const player = audioRef.current;
    if (player) {
      player.currentTime = Math.max(0, sec);
      player.play().catch(() => {});
    }
  };

  const handleJumpCitation = (cite: AudioCitation, targetView?: "cards" | "srt") => {
    if (targetView) {
      setViewMode(targetView);
    }
    const startSec = Math.max(0, cite.start_sec);
    const endSec = Math.max(cite.end_sec, startSec + 0.6);
    setActiveClipRange({ startSec, endSec, cite, loop: false });
    setActiveCiteQuote(cite);
    setHighlightedSeq(cite.seq_index);
    handleSeek(startSec, true);
    window.setTimeout(() => {
      setHighlightedSeq((prev) => (prev === cite.seq_index ? null : prev));
    }, 3200);
  };

  const handleReplayActiveClip = () => {
    if (!activeClipRange) return;
    handleSeek(activeClipRange.startSec, true);
  };

  const handleExpandActiveClip = (deltaSec = 5) => {
    if (!activeClipRange || !detail) return;
    const maxDur = detail.duration_sec || activeClipRange.endSec + deltaSec;
    const nextStart = Math.max(0, Number((activeClipRange.startSec - deltaSec).toFixed(2)));
    const nextEnd = Math.min(maxDur, Number((activeClipRange.endSec + deltaSec).toFixed(2)));
    const updated: ActiveClipRange = {
      ...activeClipRange,
      startSec: nextStart,
      endSec: nextEnd,
    };
    setActiveClipRange(updated);
    handleSeek(nextStart, true);
  };

  const handleContinueFullPlayback = () => {
    const resumeAt = audioRef.current?.currentTime ?? activeClipRange?.endSec ?? 0;
    setActiveClipRange(null);
    handleSeek(resumeAt, false);
  };

  const handleScrollToCitationSegment = (seqIndex: number) => {
    if (!seqIndex) return;
    const elId = viewMode === "srt" ? `rec-srt-${seqIndex}` : `rec-seg-${seqIndex}`;
    const el = document.getElementById(elId);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      setHighlightedSeq(seqIndex);
      window.setTimeout(() => {
        setHighlightedSeq((prev) => (prev === seqIndex ? null : prev));
      }, 2800);
    }
  };

  const normalizePoint = (item: string | SummaryPointItem): SummaryPointItem =>
    typeof item === "string" ? { text: item, citations: [] } : item;

  const renderCitationChips = (citations?: AudioCitation[]) => {
    if (!citations || citations.length === 0) return null;
    return (
      <span className="mt-1.5 flex flex-wrap items-center gap-1.5">
        {citations.map((c) => {
          const isNowPlaying =
            currentTime >= c.start_sec && currentTime <= c.end_sec + 0.15;
          return (
            <button
              key={`${c.seq_index}-${c.start_sec}`}
              type="button"
              onClick={() => handleJumpCitation(c)}
              title={`点击播放原声 · [${c.speaker_name}] ${c.quote}`}
              className={`group inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[11px] font-medium tabular-nums transition-colors ${
                isNowPlaying
                  ? "border-zinc-900 bg-[#18181b] text-white"
                  : "border-zinc-200 bg-[#f6f7f9] text-zinc-600 hover:border-zinc-900 hover:bg-[#18181b] hover:text-white"
              }`}
            >
              <Play className="h-2.5 w-2.5 fill-current" />
              <span>{fmtSec(c.start_sec)}</span>
              <span className={isNowPlaying ? "text-zinc-300" : "text-zinc-400 group-hover:text-zinc-300"}>
                · {c.speaker_name}
              </span>
            </button>
          );
        })}
      </span>
    );
  };

  const playSnippet = (speakerId: string) => {
    if (snippetAudioRef.current) {
      snippetAudioRef.current.pause();
    }
    const audio = new Audio(`/api/speakers/${speakerId}/sample`);
    snippetAudioRef.current = audio;
    audio.play().catch(() => onToast("暂无可试听的音频样本"));
  };

  const handleDelete = async (recId: string) => {
    if (!window.confirm("确定删除该条录音记录？")) return;
    try {
      await api(`/api/recordings/${recId}`, { method: "DELETE" });
      setDetail(null);
      setSelectedId(null);
      await loadList();
      onToast("录音已删除");
    } catch (err) {
      onToast("删除失败：" + (err instanceof Error ? err.message : String(err)));
    }
  };

  const startRename = (recId: string, currentTitle: string, loc: "list" | "detail") => {
    setEditingRecId(recId);
    setEditingLocation(loc);
    setEditingTitle(currentTitle);
  };

  const cancelRename = () => {
    setEditingRecId(null);
    setEditingLocation(null);
    setEditingTitle("");
  };

  const commitRename = async (recId: string) => {
    const trimmed = editingTitle.trim();
    if (!trimmed) {
      onToast("录音名称不能为空");
      return;
    }
    setSavingTitle(true);
    try {
      await api(`/api/recordings/${recId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: trimmed }),
      });
      setRecordings((prev) =>
        prev.map((r) => (r.id === recId ? { ...r, title: trimmed } : r))
      );
      setDetail((prev) => (prev && prev.id === recId ? { ...prev, title: trimmed } : prev));
      cancelRename();
      onToast("已修改录音名称");
    } catch (err) {
      onToast("改名失败：" + (err instanceof Error ? err.message : String(err)));
    } finally {
      setSavingTitle(false);
    }
  };

  const handleCopySrt = () => {
    if (!detail?.srt) {
      onToast("暂无可复制的 SRT 字幕");
      return;
    }
    navigator.clipboard.writeText(detail.srt);
    onToast("已复制 SRT 字幕");
  };

  const activePlayingSeg = React.useMemo(() => {
    if (!detail?.segments?.length) return null;
    if (currentTime > 0) {
      const hit = detail.segments.find(
        (s) => currentTime >= s.start_sec && currentTime <= s.end_sec + 0.25
      );
      if (hit) return hit;
      // If between two segments during playback, show the most recent segment started before currentTime
      let latest = null;
      for (const s of detail.segments) {
        if (s.start_sec <= currentTime) latest = s;
      }
      if (latest) return latest;
    }
    if (activeCiteQuote) {
      return detail.segments.find((s) => s.seq_index === activeCiteQuote.seq_index) || null;
    }
    return null;
  }, [detail, currentTime, activeCiteQuote]);

  const isDetailSummarizing = Boolean(
    detail &&
      (activeSummaryIds.includes(detail.id) ||
        detail.summary_status === "queued" ||
        detail.summary_status === "running")
  );

  const handleSummarize = async () => {
    if (!detail) return;
    await onTriggerBackgroundSummary(detail.id, detail.title);
  };

  const handleCopySummary = () => {
    const s = detail?.summary;
    if (!s) return;
    const fmtCites = (cites?: AudioCitation[]) =>
      cites && cites.length
        ? `（原声 ${cites.map((c) => `${fmtSec(c.start_sec)} ${c.speaker_name}`).join(" / ")}）`
        : "";
    const lines: string[] = [`# ${detail.title} 摘要`, "", s.overview];
    if (s.key_points?.length) {
      lines.push(
        "",
        "## 关键要点",
        ...s.key_points.map((raw) => {
          const p = normalizePoint(raw);
          return `- ${p.text}${fmtCites(p.citations)}`;
        })
      );
    }
    if (s.decisions?.length) {
      lines.push(
        "",
        "## 结论与决策",
        ...s.decisions.map((raw) => {
          const d = normalizePoint(raw);
          return `- ${d.text}${fmtCites(d.citations)}`;
        })
      );
    }
    if (s.action_items?.length) {
      lines.push(
        "",
        "## 待办事项",
        ...s.action_items.map(
          (a) =>
            `- [ ] ${a.title}${a.assignee ? `（负责人：${a.assignee}）` : ""}${a.due_hint ? ` 截止：${a.due_hint}` : ""}${fmtCites(a.citations)}`
        )
      );
    }
    navigator.clipboard.writeText(lines.join("\n"));
    onToast("已复制录音摘要");
  };

  const handleAddActionToTodo = async (item: RecordingActionItem, idx: number) => {
    if (!detail) return;
    setAddingTodoIdx(idx);
    try {
      await api("/api/todos", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          report_date: detail.recorded_date,
          recording_id: detail.id,
          title: item.title,
          assignee: item.assignee || "我",
          is_mine: !item.assignee || item.assignee === "我" || item.assignee === "本人",
          priority: item.priority || "medium",
          due_hint: item.due_hint || "",
          source_quote: `来源录音：${detail.title}`,
        }),
      });
      onToast("已加入当日待办列表");
    } catch (err) {
      onToast("添加待办失败：" + (err instanceof Error ? err.message : String(err)));
    } finally {
      setAddingTodoIdx(null);
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col gap-4">
      {/* Drag-and-drop Upload Strip */}
      <div
        onClick={() => !uploading && fileInputRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
        className={`flex cursor-pointer flex-wrap items-center justify-between gap-3 rounded-xl border border-dashed px-5 py-3.5 transition-colors ${
          isDragging
            ? "border-zinc-900 bg-zinc-100/80"
            : "border-zinc-300 bg-white hover:border-zinc-400 hover:bg-zinc-50/50"
        }`}
      >
        <div className="flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-zinc-200 bg-[#f6f7f9] text-zinc-700">
            <Upload className="h-4 w-4" />
          </div>
          <div>
            <div className="text-sm font-medium text-zinc-900">
              拖拽音频文件到此处，或点击上传转写
            </div>
            <div className="text-xs text-zinc-500">
              支持 WAV / MP3 / M4A / OGG / FLAC / WebM，自动分离说话人与声纹匹配
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2" onClick={(e) => e.stopPropagation()}>
          <input
            ref={fileInputRef}
            type="file"
            accept="audio/*,.wav,.mp3,.m4a,.ogg,.flac,.webm"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) handleUploadFile(f);
              e.target.value = "";
            }}
          />
          <button
            type="button"
            disabled={uploading}
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#18181b] px-3.5 py-1.5 text-xs font-medium text-white transition-colors hover:bg-zinc-800 disabled:opacity-50"
          >
            <Upload className="h-3.5 w-3.5" />
            <span>{uploading ? "处理中..." : "上传音频"}</span>
          </button>
          <button
            type="button"
            onClick={loadList}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>刷新</span>
          </button>
        </div>
      </div>

      {uploadStatus && (
        <div className="rounded-lg border border-zinc-200 bg-white px-4 py-2.5 text-xs text-zinc-700">
          {uploadStatus}
        </div>
      )}

      {/* Split Master-Detail View */}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Left List */}
        <aside className="flex min-h-0 flex-col rounded-xl border border-zinc-200/80 bg-white lg:col-span-4 xl:col-span-3">
          <div className="flex shrink-0 items-center justify-between border-b border-zinc-100 px-4 py-3">
            <h3 className="text-sm font-semibold text-zinc-900">录音列表</h3>
            <span className="text-xs text-zinc-400">{recordings.length} 条</span>
          </div>
          <div className="min-h-0 flex-1 divide-y divide-zinc-100 overflow-y-auto">
            {recordings.length === 0 ? (
              <div className="px-4 py-12 text-center text-xs text-zinc-400">暂无录音记录</div>
            ) : (
              recordings.map((rec) => {
                const active = rec.id === selectedId;
                const isEditingList = editingRecId === rec.id && editingLocation === "list";
                return (
                  <div
                    key={rec.id}
                    onClick={() => !isEditingList && setSelectedId(rec.id)}
                    className={`group block w-full cursor-pointer px-4 py-3 text-left transition-colors ${
                      active
                        ? "bg-zinc-900/[0.04] ring-1 ring-inset ring-zinc-900/10"
                        : "hover:bg-zinc-50"
                    }`}
                  >
                    {isEditingList ? (
                      <div
                        className="flex items-center gap-1"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <input
                          type="text"
                          autoFocus
                          value={editingTitle}
                          disabled={savingTitle}
                          onChange={(e) => setEditingTitle(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") commitRename(rec.id);
                            if (e.key === "Escape") cancelRename();
                          }}
                          className="min-w-0 flex-1 rounded border border-zinc-300 bg-white px-2 py-0.5 text-sm text-zinc-900 focus:border-zinc-900 focus:outline-none"
                        />
                        <button
                          type="button"
                          disabled={savingTitle}
                          onClick={() => commitRename(rec.id)}
                          className="rounded p-1 text-zinc-700 hover:bg-zinc-200/70"
                          title="保存"
                        >
                          <Check className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={cancelRename}
                          className="rounded p-1 text-zinc-400 hover:bg-zinc-200/70 hover:text-zinc-700"
                          title="取消"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    ) : (
                      <div className="flex items-center justify-between gap-2">
                        <div
                          className={`truncate text-sm font-medium ${
                            active ? "text-zinc-950" : "text-zinc-800"
                          }`}
                        >
                          {rec.title}
                        </div>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            startRename(rec.id, rec.title, "list");
                          }}
                          className="shrink-0 rounded p-1 text-zinc-400 opacity-0 transition-opacity hover:bg-zinc-200/70 hover:text-zinc-800 group-hover:opacity-100"
                          title="重命名录音"
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    )}
                    <div className="mt-1 flex items-center justify-between text-[11px] text-zinc-500">
                      <span className="inline-flex items-center gap-1">
                        <Clock className="h-3 w-3 text-zinc-400" />
                        {rec.recorded_date} · {fmtSec(rec.duration_sec)}
                      </span>
                      <span className="inline-flex items-center gap-1.5">
                        {(activeSummaryIds.includes(rec.id) ||
                          rec.summary_status === "queued" ||
                          rec.summary_status === "running") && (
                          <span className="inline-flex items-center gap-1 rounded bg-zinc-900 px-1.5 py-0.5 text-[10px] font-medium text-white">
                            <Loader2 className="h-2.5 w-2.5 animate-spin" />
                            <span>摘要中</span>
                          </span>
                        )}
                        {!activeSummaryIds.includes(rec.id) &&
                          rec.summary_status !== "queued" &&
                          rec.summary_status !== "running" &&
                          rec.has_summary && (
                            <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] font-medium text-zinc-600">
                              已摘要
                            </span>
                          )}
                        <span>
                          {rec.speaker_count || 0} 人 / {rec.segment_count || 0} 句
                        </span>
                      </span>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </aside>

        {/* Right Detail */}
        <section className="flex min-h-0 flex-col overflow-y-auto rounded-xl border border-zinc-200/80 bg-white lg:col-span-8 xl:col-span-9">
          {!detail ? (
            <div className="flex h-96 flex-col items-center justify-center text-center">
              <FileAudio className="mb-2 h-7 w-7 text-zinc-300" />
              <p className="text-xs text-zinc-500">
                {loadingDetail ? "正在加载录音详情..." : "在左侧选择一条录音以查看字幕与说话人"}
              </p>
            </div>
          ) : (
            <div className="flex flex-col">
              {/* Header */}
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-zinc-100 px-5 py-4">
                <div className="min-w-0 flex-1">
                  {editingRecId === detail.id && editingLocation === "detail" ? (
                    <div className="flex items-center gap-1.5">
                      <input
                        type="text"
                        autoFocus
                        value={editingTitle}
                        disabled={savingTitle}
                        onChange={(e) => setEditingTitle(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") commitRename(detail.id);
                          if (e.key === "Escape") cancelRename();
                        }}
                        className="w-full max-w-md rounded-lg border border-zinc-300 bg-white px-2.5 py-1 text-base font-semibold text-zinc-900 focus:border-zinc-900 focus:outline-none"
                      />
                      <button
                        type="button"
                        disabled={savingTitle}
                        onClick={() => commitRename(detail.id)}
                        className="inline-flex items-center rounded-lg bg-[#18181b] px-2.5 py-1.5 text-xs font-medium text-white hover:bg-zinc-800"
                      >
                        <Check className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={cancelRename}
                        className="inline-flex items-center rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-600 hover:bg-zinc-50"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ) : (
                    <div className="group flex items-center gap-1.5">
                      <h2
                        onDoubleClick={() => startRename(detail.id, detail.title, "detail")}
                        className="truncate text-base font-semibold text-zinc-900"
                        title="双击重命名"
                      >
                        {detail.title}
                      </h2>
                      <button
                        type="button"
                        onClick={() => startRename(detail.id, detail.title, "detail")}
                        className="rounded p-1 text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-zinc-800"
                        title="重命名录音"
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  )}
                  <p className="mt-0.5 text-xs text-zinc-500">
                    {detail.recorded_date} · 时长 {fmtSec(detail.duration_sec)} · 点击任意说话人标签可命名或合并
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={isDetailSummarizing}
                    onClick={handleSummarize}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[#18181b] px-2.5 py-1.5 text-xs font-medium text-white transition-colors hover:bg-zinc-800 disabled:opacity-60"
                  >
                    {isDetailSummarizing ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <AlignLeft className="h-3.5 w-3.5" />
                    )}
                    <span>
                      {isDetailSummarizing
                        ? "后台提取中..."
                        : detail.summary
                          ? "后台重新摘要"
                          : "后台提取摘要"}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={handleCopySrt}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
                  >
                    <Copy className="h-3.5 w-3.5" />
                    <span>复制 SRT</span>
                  </button>
                  <a
                    href={`/api/recordings/${detail.id}/srt`}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
                  >
                    <Download className="h-3.5 w-3.5" />
                    <span>导出 .srt</span>
                  </a>
                  <button
                    type="button"
                    onClick={() => onGoReportForDate(detail.recorded_date)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
                  >
                    <Calendar className="h-3.5 w-3.5" />
                    <span>查看日报</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDelete(detail.id)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-2.5 py-1.5 text-xs font-medium text-red-600 transition-colors hover:bg-red-50"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    <span>删除</span>
                  </button>
                </div>
              </div>

              {/* Sticky Audio Player + Bounded Citation Clip Controls + Live Subtitle Lyric Bar + Speaker Pills */}
              <div className="sticky top-0 z-10 space-y-2.5 border-b border-zinc-200/80 bg-[#f6f7f9]/95 px-5 py-3.5 backdrop-blur">
                <audio
                  ref={audioRef}
                  controls
                  className="h-10 w-full"
                  src={`/api/recordings/${detail.id}/audio`}
                  onPlay={() => setIsAudioPlaying(true)}
                  onPause={() => setIsAudioPlaying(false)}
                  onEnded={() => setIsAudioPlaying(false)}
                  onTimeUpdate={(e) => {
                    const t = e.currentTarget.currentTime;
                    setCurrentTime(t);
                    const range = activeClipRangeRef.current;
                    if (range && !e.currentTarget.paused && t >= range.endSec) {
                      if (range.loop) {
                        e.currentTarget.currentTime = range.startSec;
                        e.currentTarget.play().catch(() => {});
                      } else {
                        e.currentTarget.pause();
                        e.currentTarget.currentTime = range.endSec;
                        setCurrentTime(range.endSec);
                        setIsAudioPlaying(false);
                      }
                    }
                  }}
                />

                {/* Dedicated Citation Clip Player Bar (auto-stops at end_sec, supports replay / loop / +-5s context / continue full) */}
                {activeClipRange && (
                  <div className="rounded-lg border border-zinc-900/20 bg-white px-3.5 py-2.5 shadow-[0_1px_2px_rgba(0,0,0,0.04)]">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <span className="rounded bg-[#18181b] px-1.5 py-0.5 text-[10.5px] font-semibold text-white">
                          论证片段
                        </span>
                        <span className="font-semibold text-zinc-900">
                          {activeClipRange.cite.speaker_name}
                        </span>
                        <span className="font-mono text-[11px] tabular-nums text-zinc-500">
                          {fmtSec(activeClipRange.startSec)} - {fmtSec(activeClipRange.endSec)}
                          （{Math.max(0.5, activeClipRange.endSec - activeClipRange.startSec).toFixed(1)}s，播完自动暂停）
                        </span>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          onClick={handleReplayActiveClip}
                          className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50"
                        >
                          <RotateCcw className="h-3 w-3" />
                          <span>重播本段</span>
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            setActiveClipRange((prev) =>
                              prev ? { ...prev, loop: !prev.loop } : null
                            )
                          }
                          className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] font-medium transition-colors ${
                            activeClipRange.loop
                              ? "border-zinc-900 bg-[#18181b] text-white"
                              : "border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-50"
                          }`}
                        >
                          <Repeat className="h-3 w-3" />
                          <span>{activeClipRange.loop ? "循环中" : "循环"}</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => handleExpandActiveClip(5)}
                          className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50"
                          title="前后各扩展 5 秒以便听清上下文"
                        >
                          <span>前后扩 5s</span>
                        </button>
                        <button
                          type="button"
                          onClick={handleContinueFullPlayback}
                          className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50"
                        >
                          <Play className="h-2.5 w-2.5 fill-current" />
                          <span>继续播全文</span>
                        </button>
                        {activeClipRange.cite.seq_index > 0 && (
                          <button
                            type="button"
                            onClick={() =>
                              handleScrollToCitationSegment(activeClipRange.cite.seq_index)
                            }
                            className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-50"
                          >
                            <span>定位原文</span>
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setActiveClipRange(null)}
                          className="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700"
                          title="退出片段锁定"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>

                    {/* Clip-scoped progress bar */}
                    <div className="mt-2 flex items-center gap-2">
                      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-zinc-200">
                        <div
                          className="h-full rounded-full bg-[#18181b] transition-[width] duration-75"
                          style={{
                            width: `${Math.max(
                              0,
                              Math.min(
                                100,
                                ((currentTime - activeClipRange.startSec) /
                                  Math.max(0.2, activeClipRange.endSec - activeClipRange.startSec)) *
                                  100
                              )
                            )}%`,
                          }}
                        />
                      </div>
                      <span className="font-mono text-[10.5px] tabular-nums text-zinc-500">
                        {fmtSec(Math.max(activeClipRange.startSec, Math.min(currentTime, activeClipRange.endSec)))} /{" "}
                        {fmtSec(activeClipRange.endSec)}
                      </span>
                    </div>

                    {activeClipRange.cite.quote && (
                      <p className="mt-1.5 text-xs leading-relaxed text-zinc-700">
                        「{activeClipRange.cite.quote}」
                      </p>
                    )}
                  </div>
                )}

                {/* Live Lyric / Simple SRT Bar */}
                <div className="flex items-center gap-3 rounded-lg border border-zinc-200/90 bg-white px-3.5 py-2 shadow-[0_1px_2px_rgba(0,0,0,0.03)]">
                  {activePlayingSeg ? (
                    <>
                      <div className="flex shrink-0 items-center gap-2">
                        <span className="inline-flex items-center gap-1.5 rounded-md bg-zinc-100 px-2 py-0.5 text-xs font-semibold text-zinc-900">
                          <span
                            className="h-2 w-2 rounded-full"
                            style={{ backgroundColor: activePlayingSeg.speaker_color || "#2563eb" }}
                          />
                          <span>{activePlayingSeg.speaker_name}</span>
                        </span>
                        <span className="font-mono text-[11px] tabular-nums text-zinc-400">
                          {fmtSec(activePlayingSeg.start_sec)} - {fmtSec(activePlayingSeg.end_sec)}
                        </span>
                      </div>
                      <p className="min-w-0 flex-1 truncate text-sm font-medium text-zinc-900" title={activePlayingSeg.text}>
                        {activePlayingSeg.text}
                      </p>
                    </>
                  ) : (
                    <div className="flex w-full items-center justify-between text-xs text-zinc-400">
                      <span>播放音频或点击摘要引用，此处将实时同步当前说话人与原声字幕</span>
                      {detail.segments && detail.segments.length > 0 && (
                        <span className="font-mono text-[11px]">共 {detail.segments.length} 句</span>
                      )}
                    </div>
                  )}
                </div>

                {detail.speakers && detail.speakers.length > 0 && (
                  <div className="flex flex-wrap items-center gap-2">
                    {detail.speakers.map((sp) => (
                      <div
                        key={sp.id}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200/80 bg-white px-2 py-1"
                      >
                        <SpeakerBadge
                          name={sp.name}
                          color={sp.color}
                          isSelf={sp.is_self}
                          onClick={() =>
                            onOpenIdentify({
                              speakerId: sp.id,
                              currentName: sp.name,
                              recordingId: detail.id,
                              isSelf: sp.is_self,
                            })
                          }
                        />
                        <span className="text-[11px] text-zinc-500">{sp.segment_count || 0} 句</span>
                        {sp.sample_audio_path && (
                          <button
                            type="button"
                            onClick={() => playSnippet(sp.id)}
                            className="inline-flex items-center gap-1 rounded border border-zinc-200 px-1.5 py-0.5 text-[11px] text-zinc-600 transition-colors hover:bg-zinc-100"
                            title="试听该说话人样本"
                          >
                            <Play className="h-2.5 w-2.5 fill-current" />
                            <span>试听</span>
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Auto-Recommend Summary or Background Progress Banner */}
              {isDetailSummarizing ? (
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-200/80 bg-[#f6f7f9]/70 px-5 py-3">
                  <div className="flex items-center gap-2.5 text-xs text-zinc-700">
                    <Loader2 className="h-4 w-4 animate-spin text-zinc-900" />
                    <span>
                      正在后台提取摘要、待办、日程与关键节点，你可以自由切换录音或页面，完成后将自动刷新并同步至「日程与日报」。
                    </span>
                  </div>
                </div>
              ) : !detail.summary &&
                detail.segments &&
                detail.segments.length > 0 &&
                !dismissedRecommendIds[detail.id] ? (
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-200/80 bg-[#f6f7f9]/70 px-5 py-3">
                  <div className="flex items-center gap-2.5">
                    <AlignLeft className="h-4 w-4 text-zinc-700" />
                    <span className="text-xs text-zinc-700">
                      该录音尚未提取摘要，是否立即在后台提取核心要点、待办、日程与关键节点？
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={handleSummarize}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-[#18181b] px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-zinc-800"
                    >
                      <AlignLeft className="h-3.5 w-3.5" />
                      <span>后台提取摘要</span>
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        setDismissedRecommendIds((prev) => ({ ...prev, [detail.id]: true }))
                      }
                      className="rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-500 hover:bg-zinc-50 hover:text-zinc-800"
                    >
                      暂不
                    </button>
                  </div>
                </div>
              ) : null}

              {/* Per-Recording Structured Summary (Executive Hierarchy) */}
              {detail.summary && (
                <div className="border-b border-zinc-200/80 bg-white px-5 py-5">
                  <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-sm font-semibold tracking-tight text-zinc-950">内容摘要</h3>
                      {detail.summary.generator_mode && (
                        <span className="rounded border border-zinc-200 bg-zinc-50 px-1.5 py-0.5 font-mono text-[10.5px] text-zinc-500">
                          {detail.summary.generator_mode === "local"
                            ? "本地提取"
                            : detail.summary.generator_mode.replace(/^llm:/, "")}
                        </span>
                      )}
                      {((detail.summary.action_items?.length || 0) > 0 ||
                        (detail.summary.schedules?.length || 0) > 0 ||
                        (detail.summary.milestones?.length || 0) > 0) && (
                        <button
                          type="button"
                          onClick={() => onGoReportForDate(detail.recorded_date)}
                          className="inline-flex items-center gap-1 rounded border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10.5px] font-medium text-emerald-700 transition-colors hover:bg-emerald-100"
                        >
                          <Calendar className="h-3 w-3" />
                          <span>已同步至日程与日报</span>
                        </button>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={handleCopySummary}
                      className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1 text-xs font-medium text-zinc-600 transition-colors hover:bg-zinc-50"
                    >
                      <Copy className="h-3 w-3" />
                      <span>复制摘要</span>
                    </button>
                  </div>

                  {/* 1. Executive Overview Callout */}
                  {detail.summary.overview && (
                    <div className="rounded-lg border-l-[3px] border-zinc-900 bg-[#f6f7f9] px-4 py-3">
                      <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
                        核心概览
                      </div>
                      <p className="text-sm leading-relaxed text-zinc-900">{detail.summary.overview}</p>
                    </div>
                  )}

                  {/* 2. Primary Focus Grid: Actionable To-Dos + Key Decisions/Achievements */}
                  {((detail.summary.action_items && detail.summary.action_items.length > 0) ||
                    (detail.summary.decisions && detail.summary.decisions.length > 0)) && (
                    <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-12">
                      {/* Action Items (Highlighted Primary Column) */}
                      {detail.summary.action_items && detail.summary.action_items.length > 0 && (
                        <div
                          className={`rounded-xl border border-zinc-900/15 bg-zinc-50/70 p-4 ${
                            detail.summary.decisions && detail.summary.decisions.length > 0
                              ? "xl:col-span-7"
                              : "xl:col-span-12"
                          }`}
                        >
                          <div className="mb-3 flex items-center justify-between">
                            <div className="flex items-center gap-2">
                              <span className="text-xs font-semibold text-zinc-950">待办与可执行事项</span>
                              <span className="rounded-full bg-[#18181b] px-2 py-0.5 text-[10.5px] font-semibold text-white">
                                {detail.summary.action_items.length}
                              </span>
                            </div>
                            <span className="text-[11px] text-zinc-500">点击时间戳直听原声</span>
                          </div>
                          <div className="space-y-2">
                            {detail.summary.action_items.map((act, i) => {
                              const isMine =
                                !act.assignee || act.assignee === "我" || act.assignee === "本人";
                              return (
                                <div
                                  key={i}
                                  className="flex flex-wrap items-start justify-between gap-2.5 rounded-lg border border-zinc-200 bg-white px-3.5 py-2.5 shadow-[0_1px_2px_rgba(0,0,0,0.02)]"
                                >
                                  <div className="min-w-0 flex-1">
                                    <div className="flex flex-wrap items-center gap-1.5">
                                      <span className="text-[13.5px] font-semibold text-zinc-950">
                                        {act.title}
                                      </span>
                                      {isMine && (
                                        <span className="rounded bg-zinc-900 px-1.5 py-0.5 text-[10px] font-medium text-white">
                                          我的事项
                                        </span>
                                      )}
                                      {act.priority === "high" && (
                                        <span className="rounded bg-red-50 px-1.5 py-0.5 text-[10px] font-semibold text-red-600">
                                          高优先
                                        </span>
                                      )}
                                    </div>
                                    <div className="mt-1 flex flex-wrap gap-3 text-[11.5px] text-zinc-500">
                                      {act.assignee && <span>负责人：{act.assignee}</span>}
                                      {act.due_hint && <span>截止：{act.due_hint}</span>}
                                    </div>
                                    {renderCitationChips(act.citations)}
                                  </div>
                                  <button
                                    type="button"
                                    disabled={addingTodoIdx === i}
                                    onClick={() => handleAddActionToTodo(act, i)}
                                    className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-[#18181b] px-2.5 py-1.5 text-[11.5px] font-medium text-white transition-colors hover:bg-zinc-800 disabled:opacity-50"
                                  >
                                    <Plus className="h-3 w-3" />
                                    <span>加入待办</span>
                                  </button>
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      )}

                      {/* Key Decisions & Achievements */}
                      {detail.summary.decisions && detail.summary.decisions.length > 0 && (
                        <div
                          className={`rounded-xl border border-zinc-200 bg-white p-4 ${
                            detail.summary.action_items && detail.summary.action_items.length > 0
                              ? "xl:col-span-5"
                              : "xl:col-span-12"
                          }`}
                        >
                          <div className="mb-3 flex items-center gap-2">
                            <span className="text-xs font-semibold text-zinc-950">核心结论与成果</span>
                            <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-[10.5px] font-semibold text-zinc-700">
                              {detail.summary.decisions.length}
                            </span>
                          </div>
                          <ol className="space-y-2.5">
                            {detail.summary.decisions.map((raw, i) => {
                              const dec = normalizePoint(raw);
                              return (
                                <li
                                  key={i}
                                  className="rounded-lg border border-zinc-100 bg-[#f6f7f9]/80 px-3 py-2.5"
                                >
                                  <div className="flex items-start gap-2">
                                    <span className="mt-0.5 font-mono text-[11px] font-semibold text-zinc-400">
                                      {String(i + 1).padStart(2, "0")}
                                    </span>
                                    <div className="min-w-0 flex-1">
                                      <div className="text-[13px] font-semibold leading-snug text-zinc-900">
                                        {dec.text}
                                      </div>
                                      {renderCitationChips(dec.citations)}
                                    </div>
                                  </div>
                                </li>
                              );
                            })}
                          </ol>
                        </div>
                      )}
                    </div>
                  )}

                  {/* 2b. Extracted Schedules & Milestones */}
                  {((detail.summary.schedules && detail.summary.schedules.length > 0) ||
                    (detail.summary.milestones && detail.summary.milestones.length > 0)) && (
                    <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-2">
                      {detail.summary.schedules && detail.summary.schedules.length > 0 && (
                        <div className="rounded-xl border border-blue-200/80 bg-blue-50/30 p-4">
                          <div className="mb-2.5 flex items-center gap-2">
                            <CalendarClock className="h-3.5 w-3.5 text-blue-700" />
                            <span className="text-xs font-semibold text-zinc-950">提取的日程安排</span>
                            <span className="rounded-full bg-blue-100 px-2 py-0.5 text-[10.5px] font-semibold text-blue-800">
                              {detail.summary.schedules.length}
                            </span>
                          </div>
                          <div className="space-y-2">
                            {detail.summary.schedules.map((sch, i) => (
                              <div
                                key={i}
                                className="rounded-lg border border-blue-100 bg-white px-3 py-2"
                              >
                                <div className="text-[13px] font-semibold text-zinc-900">
                                  {sch.title}
                                </div>
                                <div className="mt-1 flex flex-wrap gap-3 text-[11px] text-zinc-500">
                                  {sch.time_hint && <span>时间：{sch.time_hint}</span>}
                                  {sch.target_date && <span>日期：{sch.target_date}</span>}
                                  {sch.participants && <span>参与：{sch.participants}</span>}
                                </div>
                                {renderCitationChips(sch.citations)}
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      {detail.summary.milestones && detail.summary.milestones.length > 0 && (
                        <div className="rounded-xl border border-amber-200/80 bg-amber-50/30 p-4">
                          <div className="mb-2.5 flex items-center gap-2">
                            <Flag className="h-3.5 w-3.5 text-amber-700" />
                            <span className="text-xs font-semibold text-zinc-950">提取的关键节点</span>
                            <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10.5px] font-semibold text-amber-800">
                              {detail.summary.milestones.length}
                            </span>
                          </div>
                          <div className="space-y-2">
                            {detail.summary.milestones.map((ms, i) => (
                              <div
                                key={i}
                                className="rounded-lg border border-amber-100 bg-white px-3 py-2"
                              >
                                <div className="text-[13px] font-semibold text-zinc-900">
                                  {ms.title}
                                </div>
                                <div className="mt-1 flex flex-wrap gap-3 text-[11px] text-zinc-500">
                                  {ms.due_hint && <span>节点：{ms.due_hint}</span>}
                                  {ms.target_date && <span>日期：{ms.target_date}</span>}
                                  {ms.owner && <span>负责：{ms.owner}</span>}
                                </div>
                                {renderCitationChips(ms.citations)}
                              </div>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {/* 3. Supporting Discussion Points (Compact Secondary Tier) */}
                  {detail.summary.key_points && detail.summary.key_points.length > 0 && (
                    <div className="mt-4 border-t border-zinc-100 pt-3.5">
                      <div className="mb-2 text-[11.5px] font-semibold text-zinc-500">
                        讨论要点（{detail.summary.key_points.length}）
                      </div>
                      <div className="grid grid-cols-1 gap-2 xl:grid-cols-2">
                        {detail.summary.key_points.map((raw, i) => {
                          const pt = normalizePoint(raw);
                          return (
                            <div
                              key={i}
                              className="flex items-start gap-2.5 rounded-lg border border-zinc-100 bg-[#f6f7f9]/40 px-3 py-2 text-xs leading-relaxed text-zinc-700"
                            >
                              <span className="mt-0.5 font-mono text-[11px] text-zinc-400">
                                {String(i + 1).padStart(2, "0")}
                              </span>
                              <div className="min-w-0 flex-1">
                                <div className="text-zinc-800">{pt.text}</div>
                                {renderCitationChips(pt.citations)}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* Transcript Body */}
              <div className="p-5">
                <div className="mb-3 flex items-center justify-between">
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
                  <span className="text-xs text-zinc-400">
                    点击时间戳可跳转播放
                  </span>
                </div>

                {viewMode === "cards" ? (
                  <div className="max-h-[480px] space-y-2 overflow-y-auto pr-1">
                    {detail.segments && detail.segments.length > 0 ? (
                      detail.segments.map((seg, idx) => {
                        const isPlaying =
                          currentTime > 0 &&
                          currentTime >= seg.start_sec &&
                          currentTime <= seg.end_sec + 0.15;
                        const isCited = highlightedSeq === seg.seq_index;
                        return (
                          <div
                            id={`rec-seg-${seg.seq_index}`}
                            key={seg.id || `${seg.seq_index}-${idx}`}
                            className={`rounded-lg border px-4 py-3 transition-all ${
                              isCited
                                ? "border-zinc-900 bg-zinc-900/[0.05] ring-2 ring-zinc-900/15"
                                : isPlaying
                                  ? "border-zinc-900 bg-zinc-900/[0.03]"
                                  : "border-zinc-200/70 bg-white hover:border-zinc-300"
                            }`}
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
                                      recordingId: detail.id,
                                      isSelf: Boolean(seg.speaker_is_self),
                                    })
                                  }
                                />
                                {seg.confidence !== undefined && seg.confidence > 0 && (
                                  <span className="text-[11px] text-zinc-400">
                                    {(seg.confidence * 100).toFixed(0)}%
                                  </span>
                                )}
                              </div>
                              <button
                                type="button"
                                onClick={() => handleSeek(seg.start_sec)}
                                className="font-mono text-[11px] text-zinc-400 transition-colors hover:text-zinc-900"
                              >
                                #{seg.seq_index} · {fmtSrtTime(seg.start_sec)} --&gt;{" "}
                                {fmtSrtTime(seg.end_sec)}
                              </button>
                            </div>
                            <p className="text-sm leading-relaxed text-zinc-800">{seg.text}</p>
                          </div>
                        );
                      })
                    ) : (
                      <div className="py-12 text-center text-xs text-zinc-400">暂无字幕</div>
                    )}
                  </div>
                ) : (
                  <div className="max-h-[480px] space-y-1.5 overflow-auto rounded-lg border border-zinc-200 bg-[#f6f7f9] p-3 font-mono text-xs leading-relaxed text-zinc-800">
                    {detail.segments && detail.segments.length > 0 ? (
                      detail.segments.map((seg, idx) => {
                        const isPlaying =
                          currentTime > 0 &&
                          currentTime >= seg.start_sec &&
                          currentTime <= seg.end_sec + 0.15;
                        const isCited = highlightedSeq === seg.seq_index;
                        return (
                          <div
                            id={`rec-srt-${seg.seq_index}`}
                            key={seg.id || `srt-${seg.seq_index}-${idx}`}
                            onClick={() => handleSeek(seg.start_sec)}
                            title="点击播放该段音频"
                            className={`cursor-pointer rounded-md border px-3 py-2 transition-all ${
                              isCited
                                ? "border-zinc-900 bg-white ring-2 ring-zinc-900/15"
                                : isPlaying
                                  ? "border-zinc-900 bg-white"
                                  : "border-transparent hover:border-zinc-300 hover:bg-white/80"
                            }`}
                          >
                            <div className="text-[11px] text-zinc-400">{seg.seq_index}</div>
                            <div className="text-[11px] text-zinc-500">
                              {fmtSrtTime(seg.start_sec)} --&gt; {fmtSrtTime(seg.end_sec)}
                            </div>
                            <div className="mt-0.5 text-zinc-900">
                              [{seg.speaker_name}] {seg.text}
                            </div>
                          </div>
                        );
                      })
                    ) : (
                      <div className="py-12 text-center text-xs text-zinc-400">暂无 SRT 字幕</div>
                    )}
                  </div>
                )}
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
