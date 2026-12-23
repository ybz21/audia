import React, { useEffect, useState } from "react";
import { X, GitMerge, UserCheck } from "lucide-react";
import { api } from "../lib/api";
import type { IdentifyTarget, Speaker } from "../types";

interface IdentifySpeakerModalProps {
  target: IdentifyTarget | null;
  onClose: () => void;
  onSuccess: (message: string) => void;
}

export const IdentifySpeakerModal: React.FC<IdentifySpeakerModalProps> = ({
  target,
  onClose,
  onSuccess,
}) => {
  const [name, setName] = useState("");
  const [isSelf, setIsSelf] = useState(false);
  const [mergeId, setMergeId] = useState("");
  const [enrolled, setEnrolled] = useState<Speaker[]>([]);
  const [audioAvailable, setAudioAvailable] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!target) return;
    setName(target.currentName.startsWith("说话人 ") ? "" : target.currentName);
    setIsSelf(target.isSelf);
    setMergeId("");
    setAudioAvailable(true);
    setError("");
    api<{ speakers: Speaker[] }>("/api/speakers?enrolled_only=true")
      .then((res) => setEnrolled(res.speakers || []))
      .catch(() => setEnrolled([]));
  }, [target]);

  if (!target) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = name.trim();
    if (!mergeId && !trimmed) {
      setError("请输入姓名或选择合并对象");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const res = await api<{
        speaker: Speaker;
        propagation?: { auto_merged_speakers?: number; auto_updated_segments?: number };
      }>(`/api/speakers/${target.speakerId}/identify`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: trimmed,
          is_self: isSelf,
          merge_into_speaker_id: mergeId || null,
          recording_id: target.recordingId || null,
        }),
      });
      const p = res.propagation || {};
      const suffix =
        p.auto_merged_speakers || p.auto_updated_segments
          ? `，同步关联 ${p.auto_merged_speakers || 0} 人 / ${p.auto_updated_segments || 0} 条字幕`
          : "";
      onSuccess(`已更新声纹${suffix}`);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/35 p-4 backdrop-blur-[1px]"
      onClick={onClose}
    >
      <div
        className="w-full max-w-md rounded-xl border border-zinc-200 bg-white shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-zinc-100 px-5 py-4">
          <div className="flex items-center gap-2">
            <UserCheck className="h-4 w-4 text-zinc-700" />
            <h3 className="text-sm font-semibold text-zinc-900">标识说话人</h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md p-1 text-zinc-400 transition-colors hover:bg-zinc-100 hover:text-zinc-700"
            aria-label="关闭"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 px-5 py-4">
          <div className="flex items-center justify-between rounded-lg bg-zinc-50 px-3 py-2 text-xs text-zinc-600">
            <span>当前标识</span>
            <span className="font-medium text-zinc-900">{target.currentName}</span>
          </div>

          {audioAvailable && (
            <div>
              <audio
                controls
                className="h-9 w-full"
                src={`/api/speakers/${target.speakerId}/sample`}
                onError={() => setAudioAvailable(false)}
              />
            </div>
          )}

          <div className="space-y-1.5">
            <label className="block text-xs font-medium text-zinc-700">
              说话人姓名（输入已有姓名将自动合并）
            </label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              list="modal-enrolled-names"
              placeholder="输入姓名"
              autoFocus
              className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-2 text-sm text-zinc-900 placeholder:text-zinc-400 focus:border-zinc-900 focus:outline-none"
            />
            <datalist id="modal-enrolled-names">
              {enrolled.map((s) => (
                <option key={s.id} value={s.name} />
              ))}
            </datalist>
            <label className="inline-flex cursor-pointer items-center gap-2 pt-1 text-xs text-zinc-700">
              <input
                type="checkbox"
                checked={isSelf}
                onChange={(e) => setIsSelf(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
              />
              <span>标记为本人（用于日报与个人待办归类）</span>
            </label>
          </div>

          <div className="space-y-1.5 border-t border-zinc-100 pt-3">
            <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-700">
              <GitMerge className="h-3.5 w-3.5 text-zinc-500" />
              <span>或直接合并至已有说话人</span>
            </label>
            <select
              value={mergeId}
              onChange={(e) => setMergeId(e.target.value)}
              className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-2 text-sm text-zinc-900 focus:border-zinc-900 focus:outline-none"
            >
              <option value="">不合并，按上方姓名保存</option>
              {enrolled
                .filter((s) => s.id !== target.speakerId)
                .map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                    {s.is_self ? "（本人）" : ""}
                  </option>
                ))}
            </select>
          </div>

          {error && (
            <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
              {error}
            </div>
          )}

          <div className="flex items-center justify-end gap-2 border-t border-zinc-100 pt-3">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-zinc-200 bg-white px-3.5 py-1.5 text-xs font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-[#18181b] px-4 py-1.5 text-xs font-medium text-white transition-colors hover:bg-zinc-800 disabled:opacity-50"
            >
              {saving ? "保存中..." : "确认保存"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
