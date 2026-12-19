import type { PropsWithChildren, ReactNode } from "react";

type PageHeaderProps = PropsWithChildren<{
  eyebrow?: string;
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
}>;

export function PageHeader({ eyebrow, title, description, actions, children }: PageHeaderProps) {
  return (
    <div className="mb-8 flex flex-col gap-4 border-b border-line/70 pb-6 md:flex-row md:items-end md:justify-between">
      <div className="max-w-3xl">
        {eyebrow ? (
          <p className="mb-2 text-xs font-semibold uppercase tracking-[0.18em] text-terracotta">
            {eyebrow}
          </p>
        ) : null}
        <h1 className="font-display text-4xl font-semibold leading-tight tracking-tight text-forest sm:text-5xl">
          {title}
        </h1>
        {description ? <p className="mt-3 max-w-2xl text-base leading-7 text-ink-muted">{description}</p> : null}
        {children}
      </div>
      {actions ? <div className="flex shrink-0 items-center gap-3">{actions}</div> : null}
    </div>
  );
}
