import React, { useEffect, useState } from "react";
import { Settings as SettingsIcon, X } from "lucide-react";
import { api } from "../lib/api";
import type { Settings } from "../types";

interface SettingsModalProps {
  open: boolean;
  onClose: () => void;
  onSaved: (message: string) => void;
}

export const SettingsModal: React.FC<SettingsModalProps> = ({ open, onClose, onSaved }) => {
  const [enableEnhance, setEnableEnhance] = useState(true);
  const [matchThreshold, setMatchThreshold] = useState("0.48");
  const [clusterThreshold, setClusterThreshold] = useState("0.52");
  const [language, setLanguage] = useState("");
  const [llmBaseUrl, setLlmBaseUrl] = useState("");
  const [llmModel, setLlmModel] = useState("Qwen4-35B-A3B-FP8");
  const [llmApiKey, setLlmApiKey] = useState("");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    setError("");
    api<Settings>("/api/settings")
      .then((s) => {
        setEnableEnhance(s.enable_audio_enhancement !== false);
        setMatchThreshold(String(s.speaker_match_threshold));
        setClusterThreshold(String(s.cluster_distance_threshold));
        setLanguage(s.whisper_language || "");
        setLlmBaseUrl(s.llm_base_url || "");
        setLlmModel(s.llm_model || "Qwen4-35B-A3B-FP8");
        setLlmApiKey(s.llm_api_key_set ? "__UNCHANGED__" : "");
      })
      .catch((err) => setError(err instanceof Error ? err.message : "加载设置失败"))
      .finally(() => setLoading(false));
  }, [open]);

  if (!open) return null;

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError("");
    try {
      await api<Settings>("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          enable_audio_enhancement: enableEnhance,
          speaker_match_threshold: parseFloat(matchThreshold),
          cluster_distance_threshold: parseFloat(clusterThreshold),
          whisper_language: language,
          llm_base_url: llmBaseUrl,
          llm_api_key: llmApiKey,
          llm_model: llmModel,
        }),
      });
      onSaved("系统设置已保存");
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
        className="w-full max-w-lg rounded-xl border border-zinc-200 bg-white shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-zinc-100 px-5 py-4">
          <div className="flex items-center gap-2">
            <SettingsIcon className="h-4 w-4 text-zinc-700" />
            <h3 className="text-sm font-semibold text-zinc-900">系统设置</h3>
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

        <form onSubmit={handleSave} className="space-y-4 px-5 py-4">
          {loading ? (
            <div className="py-8 text-center text-xs text-zinc-500">正在加载配置...</div>
          ) : (
            <>
              <div className="rounded-lg border border-zinc-200/80 bg-zinc-50/60 px-3.5 py-2.5">
                <label className="flex cursor-pointer items-center gap-2.5 text-xs font-medium text-zinc-800">
                  <input
                    type="checkbox"
                    checked={enableEnhance}
                    onChange={(e) => setEnableEnhance(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
                  />
                  <span>开启音频降噪与增强（GTCRN 神经降噪 + 高通滤波 + AGC）</span>
                </label>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-1">
                  <label className="block text-xs font-medium text-zinc-700">声纹匹配阈值</label>
                  <input
                    type="number"
                    step="0.02"
                    min="0.2"
                    max="0.95"
                    value={matchThreshold}
                    onChange={(e) => setMatchThreshold(e.target.value)}
                    className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-sm text-zinc-900 focus:border-zinc-900 focus:outline-none"
                  />
                </div>
                <div className="space-y-1">
                  <label className="block text-xs font-medium text-zinc-700">聚类距离阈值</label>
                  <input
                    type="number"
                    step="0.02"
                    min="0.15"
                    max="0.85"
                    value={clusterThreshold}
                    onChange={(e) => setClusterThreshold(e.target.value)}
                    className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-sm text-zinc-900 focus:border-zinc-900 focus:outline-none"
                  />
                </div>
              </div>

              <div className="space-y-1">
                <label className="block text-xs font-medium text-zinc-700">转写语言</label>
                <select
                  value={language}
                  onChange={(e) => setLanguage(e.target.value)}
                  className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-sm text-zinc-900 focus:border-zinc-900 focus:outline-none"
                >
                  <option value="">自动检测</option>
                  <option value="zh">中文</option>
                  <option value="en">英文</option>
                </select>
              </div>

              <div className="border-t border-zinc-100 pt-3">
                <div className="mb-3 text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                  摘要与日报模型接口
                </div>
                <div className="space-y-3">
                  <div className="space-y-1">
                    <label className="block text-xs font-medium text-zinc-700">
                      OpenAI 兼容服务地址
                    </label>
                    <input
                      type="text"
                      value={llmBaseUrl}
                      onChange={(e) => setLlmBaseUrl(e.target.value)}
                      placeholder="http://127.0.0.1:8888/v1"
                      className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-sm text-zinc-900 placeholder:text-zinc-400 focus:border-zinc-900 focus:outline-none"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div className="space-y-1">
                      <label className="block text-xs font-medium text-zinc-700">模型名称</label>
                      <input
                        type="text"
                        value={llmModel}
                        onChange={(e) => setLlmModel(e.target.value)}
                        placeholder="Qwen4-35B-A3B-FP8"
                        className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-sm text-zinc-900 placeholder:text-zinc-400 focus:border-zinc-900 focus:outline-none"
                      />
                    </div>
                    <div className="space-y-1">
                      <label className="block text-xs font-medium text-zinc-700">API Key</label>
                      <input
                        type="password"
                        value={llmApiKey}
                        onChange={(e) => setLlmApiKey(e.target.value)}
                        placeholder="EMPTY"
                        className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-sm text-zinc-900 placeholder:text-zinc-400 focus:border-zinc-900 focus:outline-none"
                      />
                    </div>
                  </div>
                </div>
              </div>
            </>
          )}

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
              disabled={saving || loading}
              className="rounded-lg bg-[#18181b] px-4 py-1.5 text-xs font-medium text-white transition-colors hover:bg-zinc-800 disabled:opacity-50"
            >
              {saving ? "保存中..." : "保存配置"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
