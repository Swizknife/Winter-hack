import type { ReactNode } from "react";
import { Link } from "react-router-dom";

export function PlaceholderPanel({
  title,
  detail,
  actionLabel,
  actionTo,
}: {
  title: string;
  detail: ReactNode;
  actionLabel?: string;
  actionTo?: string;
}) {
  return (
    <section className="rounded-card border border-line bg-white/70 p-6 shadow-card">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-ink-muted">M1.1 foundation</p>
          <h2 className="mt-2 font-display text-2xl font-semibold text-ink">{title}</h2>
          <div className="mt-3 max-w-2xl text-sm leading-6 text-ink-muted">{detail}</div>
        </div>
        {actionLabel && actionTo ? (
          <Link
            to={actionTo}
            className="inline-flex min-h-11 items-center justify-center rounded-full bg-forest px-5 py-2 text-sm font-medium text-parchment transition-colors duration-150 hover:bg-forest/90"
          >
            {actionLabel}
          </Link>
        ) : null}
      </div>
    </section>
  );
}
