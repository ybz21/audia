import React, { useMemo, useState } from "react";
import {
  Calendar as CalendarIcon,
  CalendarClock,
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  FileAudio,
  FileText,
  Flag,
} from "lucide-react";
import { fmtSec, todayStr } from "../lib/api";
import type { RecordingSummary } from "../types";

export interface CalendarSummary {
  recording_counts: Record<string, number>;
  report_dates: string[];
  pending_todo_counts: Record<string, number>;
  pending_schedule_counts?: Record<string, number>;
  pending_milestone_counts?: Record<string, number>;
  total_pending_todos: number;
  total_pending_by_type?: {
    todo: number;
    schedule: number;
    milestone: number;
  };
}

interface MemosCalendarSidebarProps {
  selectedDate: string;
  onSelectDate: (date: string) => void;
  summary: CalendarSummary | null;
  dayRecordings: RecordingSummary[];
  onOpenRecording: (recId: string) => void;
}

const WEEKDAYS = ["日", "一", "二", "三", "四", "五", "六"];

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

function formatDateKey(y: number, mZeroBased: number, d: number): string {
  return `${y}-${pad2(mZeroBased + 1)}-${pad2(d)}`;
}

export const MemosCalendarSidebar: React.FC<MemosCalendarSidebarProps> = ({
  selectedDate,
  onSelectDate,
  summary,
  dayRecordings,
  onOpenRecording,
}) => {
  const initialParts = selectedDate.split("-").map(Number);
  const [viewYear, setViewYear] = useState(initialParts[0] || new Date().getFullYear());
  const [viewMonth, setViewMonth] = useState((initialParts[1] || new Date().getMonth() + 1) - 1);

  const today = todayStr();
  const reportDateSet = useMemo(
    () => new Set(summary?.report_dates || []),
    [summary]
  );
  const recCounts = summary?.recording_counts || {};
  const pendingCounts = summary?.pending_todo_counts || {};

  const shiftMonth = (delta: number) => {
    const d = new Date(viewYear, viewMonth + delta, 1);
    setViewYear(d.getFullYear());
    setViewMonth(d.getMonth());
  };

  const jumpToday = () => {
    const now = new Date();
    setViewYear(now.getFullYear());
    setViewMonth(now.getMonth());
    onSelectDate(today);
  };

  // Build 42-cell (6-week) calendar grid
  const cells = useMemo(() => {
    const firstDay = new Date(viewYear, viewMonth, 1);
    const startWeekday = firstDay.getDay();
    const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
    const prevMonthDays = new Date(viewYear, viewMonth, 0).getDate();

    const list: Array<{
      key: string;
      day: number;
      inCurrentMonth: boolean;
    }> = [];

    for (let i = startWeekday - 1; i >= 0; i--) {
      const d = prevMonthDays - i;
      const dt = new Date(viewYear, viewMonth - 1, d);
      list.push({
        key: formatDateKey(dt.getFullYear(), dt.getMonth(), dt.getDate()),
        day: d,
        inCurrentMonth: false,
      });
    }

    for (let d = 1; d <= daysInMonth; d++) {
      list.push({
        key: formatDateKey(viewYear, viewMonth, d),
        day: d,
        inCurrentMonth: true,
      });
    }

    let nextDay = 1;
    while (list.length < 42) {
      const dt = new Date(viewYear, viewMonth + 1, nextDay);
      list.push({
        key: formatDateKey(dt.getFullYear(), dt.getMonth(), dt.getDate()),
        day: nextDay,
        inCurrentMonth: false,
      });
      nextDay++;
    }
    return list;
  }, [viewYear, viewMonth]);

  // Month stats
  const monthPrefix = `${viewYear}-${pad2(viewMonth + 1)}-`;
  const monthActiveDays = Object.keys(recCounts).filter((k) => k.startsWith(monthPrefix)).length;
  const monthRecordings = Object.entries(recCounts)
    .filter(([k]) => k.startsWith(monthPrefix))
    .reduce((acc, [, v]) => acc + v, 0);

  return (
    <aside className="flex min-h-0 flex-col rounded-xl border border-zinc-200/80 bg-white lg:w-[272px] lg:shrink-0">
      {/* Month Calendar */}
      <div className="border-b border-zinc-100 p-4">
        <div className="mb-3 flex items-center justify-between">
          <div className="text-sm font-semibold text-zinc-900">
            {viewYear} 年 {viewMonth + 1} 月
          </div>
          <div className="flex items-center gap-0.5">
            <button
              type="button"
              onClick={() => shiftMonth(-1)}
              className="rounded-md p-1 text-zinc-500 transition-colors hover:bg-zinc-100 hover:text-zinc-900"
              title="上个月"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={jumpToday}
              className="rounded-md px-1.5 py-0.5 text-[11px] font-medium text-zinc-500 transition-colors hover:bg-zinc-100 hover:text-zinc-900"
            >
              今
            </button>
            <button
              type="button"
              onClick={() => shiftMonth(1)}
              className="rounded-md p-1 text-zinc-500 transition-colors hover:bg-zinc-100 hover:text-zinc-900"
              title="下个月"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        <div className="mb-1.5 grid grid-cols-7 text-center text-[11px] font-medium text-zinc-400">
          {WEEKDAYS.map((w) => (
            <div key={w} className="py-0.5">
              {w}
            </div>
          ))}
        </div>

        <div className="grid grid-cols-7 gap-1 text-center">
          {cells.map((cell) => {
            const count = recCounts[cell.key] || 0;
            const hasReport = reportDateSet.has(cell.key);
            const isSelected = cell.key === selectedDate;
            const isToday = cell.key === today;

            let bgClass = "bg-transparent hover:bg-zinc-100";
            let textClass = cell.inCurrentMonth ? "text-zinc-800" : "text-zinc-300";

            if (isSelected) {
              bgClass = "bg-[#18181b] hover:bg-zinc-800";
              textClass = "text-white font-semibold";
            } else if (count >= 4) {
              bgClass = "bg-blue-200/80 hover:bg-blue-200";
              textClass = "text-blue-950 font-medium";
            } else if (count >= 1) {
              bgClass = "bg-blue-100/75 hover:bg-blue-100";
              textClass = "text-blue-900 font-medium";
            }

            return (
              <button
                key={cell.key}
                type="button"
                onClick={() => {
                  onSelectDate(cell.key);
                  if (!cell.inCurrentMonth) {
                    const [y, m] = cell.key.split("-").map(Number);
                    setViewYear(y);
                    setViewMonth(m - 1);
                  }
                }}
                title={
                  count > 0 || hasReport
                    ? `${cell.key} · ${count} 条录音${hasReport ? " · 已生成日报" : ""}`
                    : cell.key
                }
                className={`relative flex h-8 w-full flex-col items-center justify-center rounded-lg text-xs transition-colors ${bgClass} ${textClass} ${
                  isToday && !isSelected ? "ring-1 ring-inset ring-zinc-400" : ""
                }`}
              >
                <span className="leading-none">{cell.day}</span>
                {hasReport && (
                  <span
                    className={`mt-0.5 h-1 w-1 rounded-full ${
                      isSelected ? "bg-white/90" : "bg-blue-600"
                    }`}
                  />
                )}
              </button>
            );
          })}
        </div>

        <div className="mt-3 flex items-center justify-between text-[11px] text-zinc-400">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded bg-blue-100" />
            <span>有录音</span>
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-1.5 w-1.5 rounded-full bg-blue-600" />
            <span>已有日报</span>
          </span>
        </div>
      </div>

      {/* Overview & Views (Memos style) */}
      <div className="border-b border-zinc-100 px-4 py-3">
        <div className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
          统计视图
        </div>
        <div className="space-y-1.5 text-xs">
          <div className="flex items-center justify-between rounded-md px-2 py-1 text-zinc-700">
            <span className="inline-flex items-center gap-2">
              <CalendarClock className="h-3.5 w-3.5 text-blue-600" />
              <span>开放日程</span>
            </span>
            <span className="font-mono text-[11px] font-medium text-zinc-600">
              {summary?.total_pending_by_type?.schedule ?? 0}
            </span>
          </div>
          <div className="flex items-center justify-between rounded-md px-2 py-1 text-zinc-700">
            <span className="inline-flex items-center gap-2">
              <Flag className="h-3.5 w-3.5 text-amber-600" />
              <span>关键节点</span>
            </span>
            <span className="font-mono text-[11px] font-medium text-zinc-600">
              {summary?.total_pending_by_type?.milestone ?? 0}
            </span>
          </div>
          <div className="flex items-center justify-between rounded-md px-2 py-1 text-zinc-700">
            <span className="inline-flex items-center gap-2">
              <CheckSquare className="h-3.5 w-3.5 text-zinc-500" />
              <span>开放待办</span>
            </span>
            <span className="font-mono text-[11px] font-medium text-zinc-600">
              {summary?.total_pending_by_type?.todo ?? summary?.total_pending_todos ?? 0}
            </span>
          </div>
          <div className="flex items-center justify-between rounded-md px-2 py-1 text-zinc-700">
            <span className="inline-flex items-center gap-2">
              <CalendarIcon className="h-3.5 w-3.5 text-zinc-400" />
              <span>本月有记录</span>
            </span>
            <span className="font-mono text-[11px] font-medium text-zinc-500">
              {monthActiveDays} 天
            </span>
          </div>
          <div className="flex items-center justify-between rounded-md px-2 py-1 text-zinc-700">
            <span className="inline-flex items-center gap-2">
              <FileText className="h-3.5 w-3.5 text-zinc-400" />
              <span>本月录音数</span>
            </span>
            <span className="font-mono text-[11px] font-medium text-zinc-500">
              {monthRecordings} 条
            </span>
          </div>
        </div>
      </div>

      {/* Selected Day's Recordings */}
      <div className="flex min-h-0 flex-1 flex-col px-4 py-3">
        <div className="mb-2 flex items-center justify-between">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
            当日录音（{dayRecordings.length}）
          </span>
          {(pendingCounts[selectedDate] || 0) > 0 && (
            <span className="text-[11px] text-zinc-400">
              待办 {pendingCounts[selectedDate]}
            </span>
          )}
        </div>
        <div className="min-h-0 flex-1 space-y-1 overflow-y-auto pr-0.5">
          {dayRecordings.length === 0 ? (
            <div className="py-6 text-center text-xs text-zinc-400">当日暂无录音</div>
          ) : (
            dayRecordings.map((r) => (
              <button
                key={r.id}
                type="button"
                onClick={() => onOpenRecording(r.id)}
                className="flex w-full items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-left text-xs text-zinc-700 transition-colors hover:bg-zinc-100"
              >
                <span className="inline-flex min-w-0 flex-1 items-center gap-1.5">
                  <FileAudio className="h-3.5 w-3.5 shrink-0 text-zinc-400" />
                  <span className="truncate font-medium">{r.title}</span>
                </span>
                <span className="shrink-0 font-mono text-[11px] text-zinc-400">
                  {fmtSec(r.duration_sec)}
                </span>
              </button>
            ))
          )}
        </div>
      </div>
    </aside>
  );
};
