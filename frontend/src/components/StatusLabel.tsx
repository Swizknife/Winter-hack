import { Eye, Waves, BadgeCheck, CircleHelp, MessageCircleQuestion, Video } from "lucide-react";
import { cn } from "../lib/cn";
import type { QtyStatus } from "../api/types";

type Status = QtyStatus | "needs_review" | "visual";

const config: Record<Status, { label: string; icon: typeof Eye; className: string }> = {
  observed: { label: "Observed", icon: Eye, className: "border-forest/35 text-forest bg-white" },
  estimated: { label: "Estimated", icon: Waves, className: "border-amber-700/30 text-amber-900 bg-amber-50/70" },
  confirmed: { label: "Confirmed by you", icon: BadgeCheck, className: "border-forest bg-forest text-parchment" },
  unknown: { label: "Unknown", icon: CircleHelp, className: "border-ink-muted/35 text-ink-muted bg-transparent border-dashed" },
  needs_review: { label: "Needs confirmation", icon: MessageCircleQuestion, className: "border-terracotta/35 text-terracotta bg-terracotta/5" },
  visual: { label: "Seen, not said", icon: Video, className: "border-forest/20 text-forest bg-sage" },
};

export function StatusLabel({ status, className }: { status: Status; className?: string }) {
  const c = config[status];
  const Icon = c.icon;
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[12px] font-medium leading-none whitespace-nowrap", c.className, className)}>
      <Icon className="h-3.5 w-3.5" aria-hidden="true" />
      <span>{c.label}</span>
    </span>
  );
}
