import { Play } from "lucide-react";
import { cn } from "../lib/cn";
import { formatTime } from "../lib/time";

export function TimeChip({ seconds, onClick, className }: { seconds: number; onClick?: () => void; className?: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "inline-flex min-h-8 items-center gap-1.5 rounded-full bg-sage px-2.5 py-1 font-mono text-[12px] text-forest transition-colors hover:bg-forest hover:text-parchment",
        className,
      )}
      aria-label={`Play at ${formatTime(seconds)}`}
    >
      <Play className="h-3 w-3 fill-current" aria-hidden="true" />
      <span>{formatTime(seconds)}</span>
    </button>
  );
}
