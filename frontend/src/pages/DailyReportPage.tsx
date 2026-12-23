import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  CalendarClock,
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  Copy,
  Download,
  FileCode2,
  FileText,
  Flag,
  Play,
  Plus,
  Save,
  Trash2,
} from "lucide-react";
import {
  MemosCalendarSidebar,
  type CalendarSummary,
} from "../components/MemosCalendarSidebar";
import { api, downloadText, fmtSec, todayStr } from "../lib/api";
import type { AgendaItemType, ClipJumpTarget, ReportResponse, TodoItem } from "../types";

interface DailyReportPageProps {
  reportDate: string;
  refreshSignal: number;
  onReportDateChange: (date: string) => void;
  onOpenRecordingDetail: (recId: string, clip?: Omit<ClipJumpTarget, "recordingId">) => void;
  onToast: (msg: string) => void;
}

const PRIORITY_LABEL: Record<string, { text: string; cls: string }> = {
  high: { text: "高优先", cls: "border-red-200 bg-red-50 text-red-700" },
  medium: { text: "中优先", cls: "border-amber-200 bg-amber-50 text-amber-700" },
  low: { text: "低优先", cls: "border-zinc-200 bg-zinc-50 text-zinc-600" },
};

const TYPE_META: Record<
  AgendaItemType,
  {
    label: string;
    badgeCls: string;
    cardAccent: string;
    icon: React.ComponentType<{ className?: string }>;
  }
> = {
  schedule: {
    label: "日程",
    badgeCls: "border-blue-200 bg-blue-50 text-blue-700",
    cardAccent: "border-l-blue-500",
    icon: CalendarClock,
  },
  milestone: {
    label: "节点",
    badgeCls: "border-amber-200 bg-amber-50 text-amber-800",
    cardAccent: "border-l-amber-500",
    icon: Flag,
  },
  todo: {
    label: "待办",
    badgeCls: "border-zinc-200 bg-zinc-100 text-zinc-700",
    cardAccent: "border-l-zinc-700",
    icon: CheckSquare,
  },
};

export const DailyReportPage: React.FC<DailyReportPageProps> = ({
  reportDate,
  refreshSignal,
  onReportDateChange,
  onOpenRecordingDetail,
  onToast,
}) => {
  const [data, setData] = useState<ReportResponse | null>(null);
  const [calSummary, setCalSummary] = useState<CalendarSummary | null>(null);
  const [generating, setGenerating] = useState(false);
  const [viewMode, setViewMode] = useState<"structured" | "markdown">("structured");
  const [markdownDraft, setMarkdownDraft] = useState("");
  const [savingMd, setSavingMd] = useState(false);
  const [agendaScope, setAgendaScope] = useState<"open_all" | "day">("open_all");
  const [typeFilter, setTypeFilter] = useState<"all" | AgendaItemType>("all");
  const [todoFilter, setTodoFilter] = useState<"all" | "mine">("all");
  const [newItemType, setNewItemType] = useState<AgendaItemType>("todo");
  const [newTitle, setNewTitle] = useState("");
  const [newPriority, setNewPriority] = useState<"high" | "medium" | "low">("medium");
  const [newDue, setNewDue] = useState("");

  const loadCalendar = useCallback(async () => {
    try {
      const res = await api<CalendarSummary>("/api/reports/calendar-summary");
      setCalSummary(res);
    } catch {
      // ignore calendar summary errors
    }
  }, []);

  const loadReport = useCallback(async () => {
    try {
      const res = await api<ReportResponse>(`/api/reports/${reportDate}`);
      setData(res);
      setMarkdownDraft(res.report?.markdown || "");
    } catch (err) {
      onToast("加载日报失败：" + (err instanceof Error ? err.message : String(err)));
    }
  }, [reportDate, onToast]);

  useEffect(() => {
    loadReport();
    loadCalendar();
  }, [loadReport, loadCalendar, refreshSignal]);

  const shiftDate = (days: number) => {
    const d = new Date(`${reportDate}T00:00:00`);
    d.setDate(d.getDate() + days);
    const pad = (n: number) => String(n).padStart(2, "0");
    onReportDateChange(`${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`);
  };

  const handleGenerate = async () => {
    setGenerating(true);
    try {
      const res = await api<ReportResponse>(`/api/reports/${reportDate}/generate`, {
        method: "POST",
      });
      setData(res);
      setMarkdownDraft(res.report?.markdown || "");
      onToast("日报与待办已生成");
    } catch (err) {
      onToast("生成失败：" + (err instanceof Error ? err.message : String(err)));
    } finally {
      setGenerating(false);
    }
  };

  const handleSaveMarkdown = async () => {
    setSavingMd(true);
    try {
      await api(`/api/reports/${reportDate}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ markdown: markdownDraft }),
      });
      await loadReport();
      onToast("日报 Markdown 已保存");
    } catch (err) {
      onToast("保存失败：" + (err instanceof Error ? err.message : String(err)));
    } finally {
      setSavingMd(false);
    }
  };

  const handleCopyMd = () => {
    if (!markdownDraft) {
      onToast("暂无可复制的日报内容");
      return;
    }
    navigator.clipboard.writeText(markdownDraft);
    onToast("已复制 Markdown 日报");
  };

  const handleDownloadMd = () => {
    if (!markdownDraft) {
      onToast("暂无可导出的日报内容");
      return;
    }
    downloadText(`工作日报_${reportDate}.md`, markdownDraft);
  };

  const handleAddTodo = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    const title = newTitle.trim();
    if (!title) return;
    try {
      await api("/api/todos", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          report_date: reportDate,
          title,
          item_type: newItemType,
          priority: newPriority,
          due_hint: newDue.trim(),
          scheduled_time: newItemType !== "todo" ? newDue.trim() : "",
          assignee: "我",
          is_mine: true,
        }),
      });
      setNewTitle("");
      setNewDue("");
      await loadReport();
      await loadCalendar();
    } catch (err) {
      onToast("添加待办失败：" + (err instanceof Error ? err.message : String(err)));
    }
  };

  const handleToggleTodo = async (todo: TodoItem) => {
    const nextStatus = todo.status === "done" ? "pending" : "done";
    try {
      await api(`/api/todos/${todo.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: nextStatus }),
      });
      await loadReport();
      await loadCalendar();
    } catch (err) {
      onToast("更新状态失败：" + (err instanceof Error ? err.message : String(err)));
    }
  };

  const handleDeleteTodo = async (id: string) => {
    try {
      await api(`/api/todos/${id}`, { method: "DELETE" });
      await loadReport();
      await loadCalendar();
    } catch (err) {
      onToast("删除失败：" + (err instanceof Error ? err.message : String(err)));
    }
  };

  const report = data?.report || null;
  const scopedItems = useMemo(() => {
    const base =
      agendaScope === "open_all"
        ? data?.all_items || data?.todos || []
        : data?.todos || [];
    return todoFilter === "mine" ? base.filter((t) => t.is_mine) : base;
  }, [agendaScope, data, todoFilter]);

  const typeCounts = useMemo(() => {
    const counts = { all: scopedItems.length, schedule: 0, milestone: 0, todo: 0 };
    for (const item of scopedItems) {
      const tp: AgendaItemType =
        item.item_type === "schedule" || item.item_type === "milestone"
          ? item.item_type
          : "todo";
      counts[tp] += 1;
    }
    return counts;
  }, [scopedItems]);

  const filteredTodos = useMemo(() => {
    if (typeFilter === "all") return scopedItems;
    return scopedItems.filter((t) => (t.item_type || "todo") === typeFilter);
  }, [scopedItems, typeFilter]);

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col gap-4">
      {/* Top Action Bar */}
      <div className="flex min-h-[46px] shrink-0 flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold leading-tight text-zinc-900">日程与日报</h1>
          <p className="mt-1 text-xs text-zinc-500">
            开放展示从录音中提取的全部日程、待办（To Do）与关键节点，并支持按日生成工作日报。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex h-8 items-center rounded-lg border border-zinc-200 bg-white px-0.5">
            <button
              type="button"
              onClick={() => shiftDate(-1)}
              className="rounded-md p-1 text-zinc-600 transition-colors hover:bg-zinc-100"
              aria-label="前一天"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <input
              type="date"
              value={reportDate}
              onChange={(e) => e.target.value && onReportDateChange(e.target.value)}
              className="border-0 bg-transparent px-1.5 py-0.5 text-xs font-medium text-zinc-800 focus:outline-none"
            />
            <button
              type="button"
              onClick={() => shiftDate(1)}
              className="rounded-md p-1 text-zinc-600 transition-colors hover:bg-zinc-100"
              aria-label="后一天"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => onReportDateChange(todayStr())}
              className="ml-0.5 rounded-md border-l border-zinc-100 px-2 py-0.5 text-xs font-medium text-zinc-600 transition-colors hover:bg-zinc-100"
            >
              今天
            </button>
          </div>

          <button
            type="button"
            disabled={generating}
            onClick={handleGenerate}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-[#18181b] px-3.5 text-xs font-medium text-white transition-colors hover:bg-zinc-800 disabled:opacity-50"
          >
            <FileText className="h-3.5 w-3.5" />
            <span>{generating ? "生成中..." : "生成日报与待办"}</span>
          </button>
        </div>
      </div>

      {/* Main 3-Column Split: Memos Calendar Sidebar | Daily Report | Todos */}
      <div className="flex min-h-0 flex-1 flex-col gap-4 lg:flex-row">
        <MemosCalendarSidebar
          selectedDate={reportDate}
          onSelectDate={onReportDateChange}
          summary={calSummary}
          dayRecordings={data?.recordings || []}
          onOpenRecording={onOpenRecordingDetail}
        />

        <div className="grid min-h-0 min-w-0 flex-1 grid-cols-1 gap-4 lg:grid-cols-12">
          {/* Middle: Daily Report */}
          <section className="flex min-h-0 flex-col rounded-xl border border-zinc-200/80 bg-white lg:col-span-7">
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-zinc-100 px-5 py-3.5">
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold text-zinc-900">工作日报</h2>
              {report && (
                <span className="rounded-md border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[11px] text-zinc-600">
                  {report.generator_mode === "local"
                    ? "本地规则提取"
                    : report.generator_mode.replace(/^llm:/, "")}
                </span>
              )}
            </div>

            <div className="flex items-center gap-2">
              <div className="inline-flex rounded-lg border border-zinc-200 bg-[#f6f7f9] p-0.5">
                <button
                  type="button"
                  onClick={() => setViewMode("structured")}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                    viewMode === "structured"
                      ? "bg-white text-zinc-900 shadow-sm"
                      : "text-zinc-500 hover:text-zinc-800"
                  }`}
                >
                  <FileText className="h-3.5 w-3.5" />
                  <span>概览</span>
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode("markdown")}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                    viewMode === "markdown"
                      ? "bg-white text-zinc-900 shadow-sm"
                      : "text-zinc-500 hover:text-zinc-800"
                  }`}
                >
                  <FileCode2 className="h-3.5 w-3.5" />
                  <span>Markdown</span>
                </button>
              </div>
              <button
                type="button"
                onClick={handleCopyMd}
                className="inline-flex items-center gap-1 rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
              >
                <Copy className="h-3.5 w-3.5" />
                <span>复制</span>
              </button>
              <button
                type="button"
                onClick={handleDownloadMd}
                className="inline-flex items-center gap-1 rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
              >
                <Download className="h-3.5 w-3.5" />
                <span>导出 .md</span>
              </button>
            </div>
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto p-5">
            {viewMode === "structured" ? (
              report ? (
                <div className="space-y-5">
                  <div>
                    <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-zinc-400">
                      今日概述
                    </h3>
                    <p className="text-sm leading-relaxed text-zinc-800">{report.summary}</p>
                  </div>

                  <div className="border-t border-zinc-100 pt-4">
                    <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-zinc-400">
                      已完成工作
                    </h3>
                    {report.completed_work && report.completed_work.length > 0 ? (
                      <ul className="space-y-2 text-sm text-zinc-800">
                        {report.completed_work.map((item, i) => (
                          <li key={i} className="flex items-start gap-2">
                            <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-zinc-400" />
                            <span>
                              {item.content}
                              {item.source && (
                                <span className="ml-1 text-xs text-zinc-400">
                                  （{item.source}）
                                </span>
                              )}
                            </span>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="text-xs text-zinc-400">暂无记录</p>
                    )}
                  </div>

                  <div className="border-t border-zinc-100 pt-4">
                    <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-zinc-400">
                      讨论与决策要点
                    </h3>
                    {report.key_discussions && report.key_discussions.length > 0 ? (
                      <ul className="space-y-2.5 text-sm text-zinc-800">
                        {report.key_discussions.map((item, i) => (
                          <li key={i} className="rounded-lg bg-[#f6f7f9] px-3.5 py-2.5">
                            <div className="flex flex-wrap items-center gap-1.5 font-medium text-zinc-900">
                              <span>{item.topic}</span>
                              {item.speakers && (
                                <span className="text-xs font-normal text-zinc-500">
                                  · {item.speakers}
                                </span>
                              )}
                            </div>
                            <p className="mt-1 text-xs leading-relaxed text-zinc-700">
                              {item.content}
                            </p>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="text-xs text-zinc-400">暂无记录</p>
                    )}
                  </div>
                </div>
              ) : (
                <div className="flex h-64 flex-col items-center justify-center rounded-lg border border-dashed border-zinc-200 bg-[#f6f7f9]/60 text-center">
                  <FileText className="mb-2 h-6 w-6 text-zinc-300" />
                  <p className="text-xs text-zinc-500">
                    {reportDate} 共有 {data?.recordings?.length || 0} 段录音，点击右上角「生成日报与待办」
                  </p>
                </div>
              )
            ) : (
              <div className="space-y-3">
                <textarea
                  rows={18}
                  value={markdownDraft}
                  onChange={(e) => setMarkdownDraft(e.target.value)}
                  placeholder="在此编辑 Markdown 日报内容..."
                  className="w-full rounded-lg border border-zinc-200 bg-[#f6f7f9] p-3.5 font-mono text-xs leading-relaxed text-zinc-800 focus:border-zinc-900 focus:bg-white focus:outline-none"
                />
                <div className="flex justify-end">
                  <button
                    type="button"
                    disabled={savingMd}
                    onClick={handleSaveMarkdown}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[#18181b] px-4 py-1.5 text-xs font-medium text-white transition-colors hover:bg-zinc-800 disabled:opacity-50"
                  >
                    <Save className="h-3.5 w-3.5" />
                    <span>{savingMd ? "保存中..." : "保存修改"}</span>
                  </button>
                </div>
              </div>
            )}
          </div>
        </section>

        {/* Right: Open Unified Agenda (Schedules + Milestones + Todos) */}
        <section className="flex min-h-0 flex-col rounded-xl border border-zinc-200/80 bg-white lg:col-span-5">
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-zinc-100 px-5 py-3.5">
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold text-zinc-900">开放日程看板</h2>
              <span className="rounded-md bg-zinc-100 px-1.5 py-0.5 text-[11px] font-medium text-zinc-600">
                {filteredTodos.length}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <div className="inline-flex rounded-lg border border-zinc-200 bg-[#f6f7f9] p-0.5">
                <button
                  type="button"
                  onClick={() => setAgendaScope("open_all")}
                  className={`rounded-md px-2 py-1 text-[11px] font-medium transition-colors ${
                    agendaScope === "open_all"
                      ? "bg-white text-zinc-900 shadow-sm"
                      : "text-zinc-500 hover:text-zinc-800"
                  }`}
                >
                  全部开放
                </button>
                <button
                  type="button"
                  onClick={() => setAgendaScope("day")}
                  className={`rounded-md px-2 py-1 text-[11px] font-medium transition-colors ${
                    agendaScope === "day"
                      ? "bg-white text-zinc-900 shadow-sm"
                      : "text-zinc-500 hover:text-zinc-800"
                  }`}
                >
                  仅当日
                </button>
              </div>
              <div className="inline-flex rounded-lg border border-zinc-200 bg-[#f6f7f9] p-0.5">
                <button
                  type="button"
                  onClick={() => setTodoFilter("all")}
                  className={`rounded-md px-2 py-1 text-[11px] font-medium transition-colors ${
                    todoFilter === "all"
                      ? "bg-white text-zinc-900 shadow-sm"
                      : "text-zinc-500 hover:text-zinc-800"
                  }`}
                >
                  所有人
                </button>
                <button
                  type="button"
                  onClick={() => setTodoFilter("mine")}
                  className={`rounded-md px-2 py-1 text-[11px] font-medium transition-colors ${
                    todoFilter === "mine"
                      ? "bg-white text-zinc-900 shadow-sm"
                      : "text-zinc-500 hover:text-zinc-800"
                  }`}
                >
                  仅我的
                </button>
              </div>
            </div>
          </div>

          {/* Open Type Filter Strip: All / Schedule / Milestone / Todo */}
          <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-zinc-100 bg-[#f6f7f9]/60 px-5 py-2.5">
            {(
              [
                { key: "all", label: "全部", count: typeCounts.all },
                { key: "schedule", label: "日程", count: typeCounts.schedule },
                { key: "milestone", label: "节点", count: typeCounts.milestone },
                { key: "todo", label: "待办", count: typeCounts.todo },
              ] as const
            ).map((tab) => {
              const active = typeFilter === tab.key;
              return (
                <button
                  key={tab.key}
                  type="button"
                  onClick={() => setTypeFilter(tab.key)}
                  className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium transition-colors ${
                    active
                      ? "border-zinc-900 bg-[#18181b] text-white"
                      : "border-zinc-200 bg-white text-zinc-600 hover:border-zinc-300 hover:text-zinc-900"
                  }`}
                >
                  <span>{tab.label}</span>
                  <span
                    className={`rounded px-1 text-[10.5px] font-mono ${
                      active ? "bg-white/20 text-white" : "bg-zinc-100 text-zinc-500"
                    }`}
                  >
                    {tab.count}
                  </span>
                </button>
              );
            })}
          </div>

          <div className="flex min-h-0 flex-1 flex-col gap-3 p-5">
            {/* Quick Add Agenda Item */}
            <form onSubmit={handleAddTodo} className="flex shrink-0 flex-wrap items-center gap-2">
              <select
                value={newItemType}
                onChange={(e) => setNewItemType(e.target.value as AgendaItemType)}
                className="rounded-lg border border-zinc-200 bg-white px-2 py-1.5 text-xs font-medium text-zinc-700 focus:border-zinc-900 focus:outline-none"
              >
                <option value="todo">待办</option>
                <option value="schedule">日程</option>
                <option value="milestone">节点</option>
              </select>
              <input
                type="text"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                placeholder="新增日程、待办或关键节点，按回车提交"
                className="min-w-[150px] flex-1 rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-xs text-zinc-900 placeholder:text-zinc-400 focus:border-zinc-900 focus:outline-none"
              />
              <select
                value={newPriority}
                onChange={(e) => setNewPriority(e.target.value as "high" | "medium" | "low")}
                className="rounded-lg border border-zinc-200 bg-white px-2 py-1.5 text-xs text-zinc-700 focus:border-zinc-900 focus:outline-none"
              >
                <option value="medium">中</option>
                <option value="high">高</option>
                <option value="low">低</option>
              </select>
              <input
                type="text"
                value={newDue}
                onChange={(e) => setNewDue(e.target.value)}
                placeholder="时间/节点"
                className="w-24 rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 text-xs text-zinc-900 placeholder:text-zinc-400 focus:border-zinc-900 focus:outline-none"
              />
              <button
                type="submit"
                className="inline-flex items-center gap-1 rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 transition-colors hover:bg-zinc-50"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>添加</span>
              </button>
            </form>

            {/* Open Agenda Item List */}
            {filteredTodos.length === 0 ? (
              <div className="flex h-48 flex-col items-center justify-center rounded-lg border border-dashed border-zinc-200 bg-[#f6f7f9]/60 text-center">
                <CalendarClock className="mb-2 h-6 w-6 text-zinc-300" />
                <p className="text-xs text-zinc-400">
                  暂无日程、待办或节点，录完音提取摘要后将自动同步展示在此处
                </p>
              </div>
            ) : (
              <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-1">
                {filteredTodos.map((t) => {
                  const itype: AgendaItemType =
                    t.item_type === "schedule" || t.item_type === "milestone"
                      ? t.item_type
                      : "todo";
                  const tMeta = TYPE_META[itype];
                  const TypeIcon = tMeta.icon;
                  const pri = PRIORITY_LABEL[t.priority] || PRIORITY_LABEL.medium;
                  const done = t.status === "done";
                  const timeLabel = t.scheduled_time || t.due_hint;
                  return (
                    <div
                      key={t.id}
                      className={`flex items-start gap-3 rounded-lg border border-l-[3px] px-3.5 py-3 transition-colors ${
                        tMeta.cardAccent
                      } ${
                        done
                          ? "border-zinc-100 bg-zinc-50/70 opacity-70"
                          : "border-zinc-200/80 bg-white hover:border-zinc-300"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={done}
                        onChange={() => handleToggleTodo(t)}
                        className="mt-0.5 h-4 w-4 cursor-pointer rounded border-zinc-300 text-zinc-900 focus:ring-zinc-900"
                      />
                      <div className="min-w-0 flex-1 space-y-1.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className={`inline-flex items-center gap-1 rounded border px-1.5 py-px text-[10.5px] font-semibold ${tMeta.badgeCls}`}
                          >
                            <TypeIcon className="h-2.5 w-2.5" />
                            <span>{tMeta.label}</span>
                          </span>
                          <span
                            className={`text-sm font-medium ${
                              done ? "text-zinc-400 line-through" : "text-zinc-900"
                            }`}
                          >
                            {t.title}
                          </span>
                        </div>
                        <div className="flex flex-wrap items-center gap-2 text-[11px] text-zinc-500">
                          <span className="font-mono text-zinc-500">{t.report_date}</span>
                          {timeLabel && (
                            <span className="rounded bg-zinc-100 px-1.5 py-px font-medium text-zinc-700">
                              {timeLabel}
                            </span>
                          )}
                          <span className={`rounded border px-1.5 py-px font-medium ${pri.cls}`}>
                            {pri.text}
                          </span>
                          <span>
                            {itype === "schedule" ? "参与：" : "负责："}
                            {t.assignee}
                            {t.is_mine && t.assignee !== "我" ? "（本人）" : ""}
                          </span>
                        </div>
                        {t.recording_id && (
                          <div className="flex flex-wrap items-center gap-2 pt-0.5">
                            <button
                              type="button"
                              onClick={() =>
                                onOpenRecordingDetail(
                                  t.recording_id as string,
                                  t.source_start_sec !== null && t.source_start_sec !== undefined
                                    ? {
                                        startSec: t.source_start_sec,
                                        endSec: t.source_end_sec ?? undefined,
                                        quote: t.source_quote,
                                      }
                                    : undefined
                                )
                              }
                              className="inline-flex items-center gap-1 rounded border border-zinc-200 bg-[#f6f7f9] px-1.5 py-0.5 text-[10.5px] font-medium text-zinc-600 transition-colors hover:border-zinc-900 hover:bg-[#18181b] hover:text-white"
                            >
                              <Play className="h-2.5 w-2.5 fill-current" />
                              <span>
                                {t.source_recording_title || "查看来源录音"}
                                {t.source_start_sec !== null && t.source_start_sec !== undefined
                                  ? ` · ${fmtSec(t.source_start_sec)}`
                                  : ""}
                              </span>
                            </button>
                          </div>
                        )}
                        {t.source_quote && (
                          <p className="pt-0.5 text-[11px] leading-relaxed text-zinc-400">
                            {t.source_quote}
                          </p>
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={() => handleDeleteTodo(t.id)}
                        className="rounded p-1 text-zinc-400 transition-colors hover:bg-red-50 hover:text-red-600"
                        aria-label="删除"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </section>
        </div>
      </div>
    </div>
  );
};
