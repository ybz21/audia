import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AudioLines,
  CalendarCheck2,
  FileAudio2,
  Loader2,
  Mic,
  Settings as SettingsIcon,
  Users,
} from "lucide-react";
import { IdentifySpeakerModal } from "./components/IdentifySpeakerModal";
import { SettingsModal } from "./components/SettingsModal";
import { api, todayStr } from "./lib/api";
import { DailyReportPage } from "./pages/DailyReportPage";
import { LiveRecordingPage } from "./pages/LiveRecordingPage";
import { RecordingsPage } from "./pages/RecordingsPage";
import { SpeakersPage } from "./pages/SpeakersPage";
import type {
  ClipJumpTarget,
  HealthStatus,
  IdentifyTarget,
  Speaker,
  SummaryStatus,
  TabKey,
} from "./types";

const NAV_ITEMS: { key: TabKey; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { key: "live", label: "实时录音", icon: Mic },
  { key: "recordings", label: "录音记录", icon: FileAudio2 },
  { key: "speakers", label: "声纹库", icon: Users },
  { key: "report", label: "日程与日报", icon: CalendarCheck2 },
];

export const App: React.FC = () => {
  const [activeTab, setActiveTab] = useState<TabKey>("live");
  const [healthText, setHealthText] = useState("连接中");
  const [healthOk, setHealthOk] = useState<boolean | null>(null);
  const [enrolledCount, setEnrolledCount] = useState(0);
  const [selectedRecordingId, setSelectedRecordingId] = useState<string | null>(null);
  const [pendingClipJump, setPendingClipJump] = useState<ClipJumpTarget | null>(null);
  const [reportDate, setReportDate] = useState<string>(todayStr());
  const [identifyTarget, setIdentifyTarget] = useState<IdentifyTarget | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [refreshSignal, setRefreshSignal] = useState(0);
  const [toastMsg, setToastMsg] = useState<string | null>(null);
  const [activeSummaryIds, setActiveSummaryIds] = useState<string[]>([]);

  const liveWsRef = useRef<WebSocket | null>(null);
  const toastTimerRef = useRef<number | null>(null);

  const showToast = useCallback((msg: string) => {
    setToastMsg(msg);
    if (toastTimerRef.current !== null) {
      window.clearTimeout(toastTimerRef.current);
    }
    toastTimerRef.current = window.setTimeout(() => {
      setToastMsg(null);
    }, 3600);
  }, []);

  const triggerBackgroundSummary = useCallback(
    async (recordingId: string, title?: string) => {
      try {
        await api<{ recording_id: string; status: SummaryStatus }>(
          `/api/recordings/${recordingId}/summarize`,
          { method: "POST" }
        );
        setActiveSummaryIds((prev) =>
          prev.includes(recordingId) ? prev : [...prev, recordingId]
        );
        setRefreshSignal((s) => s + 1);
        showToast(
          title
            ? `已提交后台提取「${title}」摘要，可继续其他操作`
            : "已提交后台提取摘要，可继续其他操作"
        );
      } catch (err) {
        showToast("提交摘要任务失败：" + (err instanceof Error ? err.message : String(err)));
      }
    },
    [showToast]
  );

  // Poll active background summary jobs so completion updates UI regardless of active tab
  useEffect(() => {
    if (activeSummaryIds.length === 0) return;
    let cancelled = false;
    const poll = async () => {
      const completed: Array<{ id: string; title: string; status: SummaryStatus; error?: string | null }> = [];
      for (const recId of activeSummaryIds) {
        try {
          const st = await api<{
            recording_id: string;
            title: string;
            status: SummaryStatus;
            error?: string | null;
          }>(`/api/recordings/${recId}/summary-status`);
          if (st.status === "completed" || st.status === "failed" || st.status === "idle") {
            completed.push({ id: recId, title: st.title, status: st.status, error: st.error });
          }
        } catch {
          // ignore transient poll errors
        }
      }
      if (cancelled || completed.length === 0) return;
      const doneSet = new Set(completed.map((c) => c.id));
      setActiveSummaryIds((prev) => prev.filter((id) => !doneSet.has(id)));
      setRefreshSignal((s) => s + 1);
      const first = completed[0];
      if (first.status === "completed") {
        showToast(`「${first.title}」摘要、待办与日程节点已后台提取完成`);
      } else if (first.status === "failed") {
        showToast(`「${first.title}」摘要提取失败：${first.error || "未知错误"}`);
      }
    };
    const timer = window.setInterval(poll, 2200);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [activeSummaryIds, showToast]);

  const refreshEnrolled = useCallback(async () => {
    try {
      const data = await api<{ speakers: Speaker[] }>("/api/speakers?enrolled_only=true");
      setEnrolledCount((data.speakers || []).length);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    api<HealthStatus>("/api/health")
      .then((h) => {
        const shortAsr = (h.asr_model || "").split("/").pop() || "ASR";
        setHealthText(`${shortAsr} · ${h.asr_device}`);
        setHealthOk(true);
      })
      .catch(() => {
        setHealthText("服务离线");
        setHealthOk(false);
      });
    refreshEnrolled();
  }, [refreshEnrolled]);

  const handleOpenRecordingDetail = (recId: string, clip?: Omit<ClipJumpTarget, "recordingId">) => {
    setSelectedRecordingId(recId);
    if (clip && clip.startSec !== undefined) {
      setPendingClipJump({ recordingId: recId, ...clip });
    } else {
      setPendingClipJump(null);
    }
    setActiveTab("recordings");
    setRefreshSignal((s) => s + 1);
  };

  const handleGoReportForDate = (date: string) => {
    setReportDate(date);
    setActiveTab("report");
  };

  const handleIdentifySuccess = (msg: string) => {
    showToast(msg);
    refreshEnrolled();
    setRefreshSignal((s) => s + 1);
    if (liveWsRef.current && liveWsRef.current.readyState === WebSocket.OPEN) {
      liveWsRef.current.send(JSON.stringify({ type: "refresh_speakers" }));
    }
  };

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-[#f6f7f9] text-[#18181b]">
      {/* Top Navigation Bar */}
      <header className="z-30 shrink-0 border-b border-zinc-200/80 bg-white/95 backdrop-blur">
        <div className="flex h-14 w-full items-center justify-between gap-4 px-5">
          <div className="flex items-center gap-6">
            <div className="flex items-center gap-2">
              <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-[#18181b] text-white">
                <AudioLines className="h-4 w-4" />
              </div>
              <div className="flex items-baseline gap-1.5">
                <span className="text-sm font-semibold tracking-tight text-zinc-900">声记</span>
                <span className="font-mono text-xs font-medium text-zinc-400">Audia</span>
              </div>
            </div>

            <nav className="flex items-center gap-1" role="tablist">
              {NAV_ITEMS.map(({ key, label, icon: Icon }) => {
                const active = activeTab === key;
                return (
                  <button
                    key={key}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => setActiveTab(key)}
                    className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                      active
                        ? "bg-zinc-900 text-white"
                        : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    <span>{label}</span>
                  </button>
                );
              })}
            </nav>
          </div>

          <div className="flex items-center gap-2.5">
            {activeSummaryIds.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  setSelectedRecordingId(activeSummaryIds[0]);
                  setActiveTab("recordings");
                }}
                className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-900/15 bg-zinc-900/[0.04] px-2.5 py-1 text-[11px] font-medium text-zinc-800 transition-colors hover:bg-zinc-900/[0.08]"
              >
                <Loader2 className="h-3 w-3 animate-spin text-zinc-700" />
                <span>后台提取摘要中 ({activeSummaryIds.length})</span>
              </button>
            )}

            <div className="hidden items-center gap-2 rounded-lg border border-zinc-200/80 bg-[#f6f7f9] px-2.5 py-1 text-[11px] font-medium text-zinc-600 sm:inline-flex">
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  healthOk === true
                    ? "bg-emerald-500"
                    : healthOk === false
                      ? "bg-red-500"
                      : "bg-zinc-400"
                }`}
              />
              <span className="font-mono">{healthText}</span>
            </div>

            <button
              type="button"
              onClick={() => setSettingsOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
            >
              <SettingsIcon className="h-3.5 w-3.5" />
              <span>设置</span>
            </button>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="flex min-h-0 w-full flex-1 flex-col overflow-y-auto px-5 py-4">
        <div className={activeTab === "live" ? "flex min-h-0 flex-1 flex-col" : "hidden"}>
          <LiveRecordingPage
            enrolledCount={enrolledCount}
            onEnrolledCountChange={setEnrolledCount}
            onOpenIdentify={setIdentifyTarget}
            onOpenRecordingDetail={handleOpenRecordingDetail}
            onTriggerBackgroundSummary={triggerBackgroundSummary}
            activeSummaryIds={activeSummaryIds}
            onToast={showToast}
            wsRef={liveWsRef}
          />
        </div>

        {activeTab === "recordings" && (
          <RecordingsPage
            initialSelectedId={selectedRecordingId}
            pendingClipJump={pendingClipJump}
            onConsumeClipJump={() => setPendingClipJump(null)}
            refreshSignal={refreshSignal}
            activeSummaryIds={activeSummaryIds}
            onTriggerBackgroundSummary={triggerBackgroundSummary}
            onOpenIdentify={setIdentifyTarget}
            onGoReportForDate={handleGoReportForDate}
            onToast={showToast}
          />
        )}

        {activeTab === "speakers" && (
          <SpeakersPage
            refreshSignal={refreshSignal}
            onEnrolledCountChange={setEnrolledCount}
            onOpenIdentify={setIdentifyTarget}
            onToast={showToast}
          />
        )}

        {activeTab === "report" && (
          <DailyReportPage
            reportDate={reportDate}
            refreshSignal={refreshSignal}
            onReportDateChange={setReportDate}
            onOpenRecordingDetail={handleOpenRecordingDetail}
            onToast={showToast}
          />
        )}
      </main>

      {/* Modals */}
      <IdentifySpeakerModal
        target={identifyTarget}
        onClose={() => setIdentifyTarget(null)}
        onSuccess={handleIdentifySuccess}
      />

      <SettingsModal
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        onSaved={showToast}
      />

      {/* Toast Notification */}
      {toastMsg && (
        <div className="fixed bottom-5 right-5 z-50 rounded-lg border border-zinc-800 bg-[#18181b] px-4 py-2.5 text-xs font-medium text-white shadow-lg">
          {toastMsg}
        </div>
      )}
    </div>
  );
};

export default App;
