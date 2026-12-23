import React from "react";

interface SpeakerBadgeProps {
  name: string;
  color?: string;
  isSelf?: boolean;
  onClick?: () => void;
  title?: string;
}

export const SpeakerBadge: React.FC<SpeakerBadgeProps> = ({
  name,
  color = "#3b82f6",
  isSelf = false,
  onClick,
  title = "点击命名或合并说话人",
}) => {
  return (
    <button
      type="button"
      onClick={onClick}
      title={title}
      className="inline-flex items-center gap-1.5 rounded-md border border-zinc-200 bg-white px-2 py-0.5 text-xs font-medium text-zinc-800 transition-colors hover:border-zinc-300 hover:bg-zinc-50"
    >
      <span
        className="h-2 w-2 shrink-0 rounded-full"
        style={{ backgroundColor: color || "#3b82f6" }}
      />
      <span className="truncate max-w-[140px]">{name}</span>
      {isSelf && (
        <span className="rounded bg-zinc-900 px-1 py-px text-[10px] font-medium leading-tight text-white">
          本人
        </span>
      )}
    </button>
  );
};
