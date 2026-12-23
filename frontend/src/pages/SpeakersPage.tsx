import React, { useCallback, useEffect, useState } from "react";
import {
  Check,
  Edit3,
  GitMerge,
  RefreshCw,
  RotateCcw,
  Trash2,
  UserCheck,
  UserPlus,
} from "lucide-react";
import { SpeakerBadge } from "../components/SpeakerBadge";
import { api } from "../lib/api";
import type { IdentifyTarget, Speaker } from "../types";

interface SpeakersPageProps {
  refreshSignal: number;
  onEnrolledCountChange: (count: number) => void;
  onOpenIdentify: (target: IdentifyTarget) => void;
  onToast: (msg: string) => void;
}

export const SpeakersPage: React.FC<SpeakersPageProps> = ({
  refreshSignal,
  onEnrolledCountChange,
  onOpenIdentify,
  onToast,
}) => {
  const [speakers, setSpeakers] = useState<Speaker[]>([]);
  const [showEnroll, setShowEnroll] = useState(false);
  const [enrollName, setEnrollName] = useState("");
  const [enrollIsSelf, setEnrollIsSelf] = useState(false);
  const [enrollFile, setEnrollFile] = useState<File | null>(null);
  const [enrolling, setEnrolling] = useState(false);
  const [relinking, setRelinking] = useState(false);
  const [quickNames, setQuickNames] = useState<Record<string, string>>({});

  const loadSpeakers = useCallback(async () => {
    try {
      const data = await api<{ speakers: Speaker[] }>("/api/speakers");
      const list = data.speakers || [];
      setSpeakers(list);
      onEnrolledCountChange(list.filter((s) => s.is_enrolled).length);
    } catch (err) {
      onToast("加载声纹库失败：" + (err instanceof Error ? err.message : String(err)));
    }
  }, [onEnrolledCountChange, onToast]);

  useEffect(() => {
    loadSpeakers();
  }, [loadSpeakers, refreshSignal]);

  const enrolled = speakers.filter((s) => s.is_enrolled);
  const unidentified = speakers.filter((s) => !s.is_enrolled);

  const handleGlobalRelink = async () => {
    setRelinking(true);
    try {
      const res = await api<{
        merged_same_name?: number;
        matched_to_enrolled?: number;
        merged_unknown_clusters?: number;
      }>("/api/speakers/global-relink", { method: "POST" });
      await loadSpeakers();
      onToast(
        `归并完成：同名合并 ${res.merged_same_name || 0}、匹配建档 ${res.matched_to_enrolled || 0}、跨录音聚类 ${res.merged_unknown_clusters || 0}`
      );
    } catch (err) {
      onToast("归并失败：" + (err instanceof Error ? err.message : String(err)));
    } finally {
      setRelinking(false);
    }
  };

  const handleEnrollSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const clean = enrollName.trim();
    if (!clean || !enrollFile) {
      onToast("请填写姓名并选择音频样本");
      return;
    }
    setEnrolling(true);
    try {
      const fd = new FormData();
      fd.append("name", clean);
      fd.append("is_self", enrollIsSelf ? "true" : "false");
      fd.append("file", enrollFile);
      await api("/api/speakers/enroll", { method: "POST", body: fd });
      setEnrollName("");
      setEnrollIsSelf(false);
      setEnrollFile(null);
      setShowEnroll(false);
      await loadSpeakers();
      onToast(`已完成「${clean}」声纹建档`);
    } catch (err) {
      onToast("建档失败：" + (err instanceof Error ? err.message : String(err)));
    } finally {
      setEnrolling(false);
    }
  };

  const handleQuickIdentify = async (id: string) => {
    const name = (quickNames[id] || "").trim();
    if (!name) {
      onToast("请输入说话人姓名");
      return;
    }
    try {
      const res = await api<{ propagation?: { auto_merged_speakers?: number } }>(
        `/api/speakers/${id}/identify`,
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name }),
        }
      );
      const merged = res.propagation?.auto_merged_speakers || 0;
      setQuickNames((prev) => {
        const next = { ...prev };
        delete next[id];
        return next;
      });
      await loadSpeakers();
      onToast(
        `已保存为「${name}」${merged ? `，同步归并 ${merged} 条历史声纹` : ""}`
      );
    } catch (err) {
      onToast("保存失败：" + (err instanceof Error ? err.message : String(err)));
    }
  };

  const handleSetSelf = async (sp: Speaker) => {
    try {
      await api(`/api/speakers/${sp.id}/identify`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: sp.name, is_self: true }),
      });
      await loadSpeakers();
      onToast(`已将「${sp.name}」设为本人`);
    } catch (err) {
      onToast("操作失败：" + (err instanceof Error ? err.message : String(err)));
    }
  };

  const handleResetAdaptation = async (sp: Speaker) => {
    try {
      await api(`/api/speakers/${sp.id}/reset-adaptation`, { method: "POST" });
      await loadSpeakers();
      onToast(`已重置「${sp.name}」的自适应阈值与子原型`);
    } catch (err) {
      onToast("重置失败：" + (err instanceof Error ? err.message : String(err)));
    }
  };

  const handleRemoveSpeaker = async (sp: Speaker) => {
    if (!window.confirm(`确定删除声纹记录「${sp.name}」？`)) return;
    try {
      await api(`/api/speakers/${sp.id}`, { method: "DELETE" });
      await loadSpeakers();
      onToast("声纹记录已删除");
    } catch (err) {
      onToast("删除失败：" + (err instanceof Error ? err.message : String(err)));
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col gap-4">
      {/* Header Bar */}
      <div className="flex min-h-[46px] shrink-0 flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold leading-tight text-zinc-900">全局声纹库</h1>
          <p className="mt-1 text-xs text-zinc-500">
            跨录音全局共享说话人声纹。支持多原型自学习、个性化自适应阈值，命名已有姓名自动合并并回溯历史录音。
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={relinking}
            onClick={handleGlobalRelink}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-[#18181b] px-3.5 text-xs font-medium text-white transition-colors hover:bg-zinc-800 disabled:opacity-50"
          >
            <GitMerge className="h-3.5 w-3.5" />
            <span>{relinking ? "归并处理中..." : "全局聚类与归并"}</span>
          </button>
          <button
            type="button"
            onClick={() => setShowEnroll((v) => !v)}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-3.5 text-xs font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
          >
            <UserPlus className="h-3.5 w-3.5" />
            <span>上传样本建档</span>
          </button>
          <button
            type="button"
            onClick={loadSpeakers}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-3 text-xs font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>刷新</span>
          </button>
        </div>
      </div>

      <datalist id="speakers-enrolled-names">
        {enrolled.map((s) => (
          <option key={s.id} value={s.name} />
        ))}
      </datalist>

      {/* Enroll Drawer */}
      {showEnroll && (
        <form
          onSubmit={handleEnrollSubmit}
          className="rounded-xl border border-zinc-200 bg-white p-4"
        >
          <div className="mb-3 text-xs font-semibold text-zinc-900">上传人声样本建立新声纹档案</div>
          <div className="flex flex-wrap items-center gap-3">
            <input
              type="text"
              value={enrollName}
              onChange={(e) => setEnrollName(e.target.value)}
              placeholder="说话人姓名"
              className="w-44 rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-sm text-zinc-900 placeholder:text-zinc-400 focus:border-zinc-900 focus:outline-none"
            />
            <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-zinc-700">
              <input
                type="checkbox"
                checked={enrollIsSelf}
                onChange={(e) => setEnrollIsSelf(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
              />
              <span>标记为本人</span>
            </label>
            <input
              type="file"
              accept="audio/*"
              onChange={(e) => setEnrollFile(e.target.files?.[0] || null)}
              className="text-xs text-zinc-600 file:mr-2 file:rounded-md file:border file:border-zinc-200 file:bg-zinc-50 file:px-2.5 file:py-1 file:text-xs file:font-medium file:text-zinc-700 hover:file:bg-zinc-100"
            />
            <button
              type="submit"
              disabled={enrolling}
              className="rounded-lg bg-[#18181b] px-4 py-1.5 text-xs font-medium text-white transition-colors hover:bg-zinc-800 disabled:opacity-50"
            >
              {enrolling ? "提取中..." : "提交建档"}
            </button>
          </div>
        </form>
      )}

      {/* Enrolled Speakers */}
      <section className="rounded-xl border border-zinc-200/80 bg-white">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-100 px-5 py-3.5">
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold text-zinc-900">已标识说话人</h2>
            <span className="rounded-md bg-zinc-100 px-1.5 py-0.5 text-[11px] font-medium text-zinc-600">
              {enrolled.length}
            </span>
          </div>
          <span className="text-xs text-zinc-400">
            标记为「本人」后，日报将按本人视角归类工作与待办
          </span>
        </div>

        <div className="p-5">
          {enrolled.length === 0 ? (
            <div className="rounded-lg border border-dashed border-zinc-200 bg-[#f6f7f9]/60 py-10 text-center text-xs text-zinc-400">
              暂无已标识说话人
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-3">
              {enrolled.map((sp) => {
                const hasAdaptation =
                  sp.match_threshold != null || (sp.feedback_count || 0) > 0;
                return (
                  <div
                    key={sp.id}
                    className="flex flex-col justify-between gap-3 rounded-xl border border-zinc-200/80 bg-white p-4 transition-colors hover:border-zinc-300"
                  >
                    <div className="space-y-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <SpeakerBadge
                          name={sp.name}
                          color={sp.color}
                          isSelf={sp.is_self}
                          onClick={() =>
                            onOpenIdentify({
                              speakerId: sp.id,
                              currentName: sp.name,
                              isSelf: sp.is_self,
                            })
                          }
                        />
                        <span className="text-[11px] text-zinc-500">
                          {sp.sample_count} 样本 · {sp.prototype_count || 1} 子原型
                        </span>
                      </div>

                      <div className="grid grid-cols-2 gap-2 rounded-lg bg-[#f6f7f9] px-3 py-2 text-[11px]">
                        <div>
                          <span className="text-zinc-400">自适应阈值</span>
                          <div className="mt-0.5 font-mono font-medium text-zinc-800">
                            {sp.match_threshold != null
                              ? Number(sp.match_threshold).toFixed(2)
                              : "默认"}
                          </div>
                        </div>
                        <div>
                          <span className="text-zinc-400">纠偏学习次数</span>
                          <div className="mt-0.5 font-mono font-medium text-zinc-800">
                            {sp.feedback_count || 0} 次
                          </div>
                        </div>
                      </div>

                      {sp.sample_audio_path && (
                        <audio
                          controls
                          className="h-8 w-full"
                          src={`/api/speakers/${sp.id}/sample`}
                        />
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5 border-t border-zinc-100 pt-2.5">
                      <button
                        type="button"
                        onClick={() =>
                          onOpenIdentify({
                            speakerId: sp.id,
                            currentName: sp.name,
                            isSelf: sp.is_self,
                          })
                        }
                        className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1 text-[11px] font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
                      >
                        <Edit3 className="h-3 w-3" />
                        <span>编辑</span>
                      </button>
                      {!sp.is_self && (
                        <button
                          type="button"
                          onClick={() => handleSetSelf(sp)}
                          className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1 text-[11px] font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
                        >
                          <UserCheck className="h-3 w-3" />
                          <span>设为本人</span>
                        </button>
                      )}
                      {hasAdaptation && (
                        <button
                          type="button"
                          onClick={() => handleResetAdaptation(sp)}
                          className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 py-1 text-[11px] font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
                        >
                          <RotateCcw className="h-3 w-3" />
                          <span>重置学习</span>
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => handleRemoveSpeaker(sp)}
                        className="ml-auto inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-white px-2 py-1 text-[11px] font-medium text-zinc-500 transition-colors hover:border-red-200 hover:bg-red-50 hover:text-red-600"
                        title="删除声纹"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </section>

      {/* Unidentified Speakers */}
      <section className="rounded-xl border border-zinc-200/80 bg-white">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-100 px-5 py-3.5">
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold text-zinc-900">待标识说话人</h2>
            <span className="rounded-md bg-zinc-100 px-1.5 py-0.5 text-[11px] font-medium text-zinc-600">
              {unidentified.length}
            </span>
          </div>
          <span className="text-xs text-zinc-400">
            输入姓名后按回车即可快速归档，输入已有姓名将自动合并
          </span>
        </div>

        <div className="p-5">
          {unidentified.length === 0 ? (
            <div className="rounded-lg border border-dashed border-zinc-200 bg-[#f6f7f9]/60 py-10 text-center text-xs text-zinc-400">
              全部说话人均已完成标识
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-3">
              {unidentified.map((sp) => (
                <div
                  key={sp.id}
                  className="flex flex-col gap-3 rounded-xl border border-zinc-200/80 bg-white p-4"
                >
                  <div className="flex items-center justify-between gap-2">
                    <SpeakerBadge
                      name={sp.name}
                      color={sp.color}
                      isSelf={false}
                      onClick={() =>
                        onOpenIdentify({
                          speakerId: sp.id,
                          currentName: sp.name,
                          isSelf: false,
                        })
                      }
                    />
                    <span className="text-[11px] text-zinc-500">{sp.sample_count} 份样本</span>
                  </div>

                  {sp.sample_audio_path && (
                    <audio
                      controls
                      className="h-8 w-full"
                      src={`/api/speakers/${sp.id}/sample`}
                    />
                  )}

                  <div className="flex items-center gap-1.5">
                    <input
                      type="text"
                      list="speakers-enrolled-names"
                      value={quickNames[sp.id] || ""}
                      onChange={(e) =>
                        setQuickNames((prev) => ({ ...prev, [sp.id]: e.target.value }))
                      }
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          handleQuickIdentify(sp.id);
                        }
                      }}
                      placeholder="输入姓名后回车归档"
                      className="min-w-0 flex-1 rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 text-xs text-zinc-900 placeholder:text-zinc-400 focus:border-zinc-900 focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => handleQuickIdentify(sp.id)}
                      className="inline-flex items-center gap-1 rounded-lg bg-[#18181b] px-2.5 py-1.5 text-xs font-medium text-white transition-colors hover:bg-zinc-800"
                    >
                      <Check className="h-3.5 w-3.5" />
                      <span>确认</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => handleRemoveSpeaker(sp)}
                      className="inline-flex items-center rounded-lg border border-zinc-200 bg-white p-1.5 text-zinc-400 transition-colors hover:border-red-200 hover:bg-red-50 hover:text-red-600"
                      title="删除"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </section>
    </div>
  );
};
