import { Link, NavLink, Outlet } from "react-router-dom";
import { useLocale } from "../app/locale";

const navLinkClass = ({ isActive }: { isActive: boolean }) =>
  `rounded-md px-3 py-2 text-sm font-medium transition-colors duration-150 ${
    isActive ? "bg-sage text-forest" : "text-ink-muted hover:text-ink hover:bg-sage/70"
  }`;

export function AppShell() {
  const { locale, setLocale, t } = useLocale();
  return (
    <div className="min-h-screen bg-parchment text-ink">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-white focus:px-4 focus:py-2 focus:text-forest focus:shadow-card"
      >
        {t("Skip to content", "Skip to content")}
      </a>
      <header className="sticky top-0 z-30 border-b border-line/80 bg-parchment/92 backdrop-blur">
        <div className="mx-auto flex max-w-content flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6 sm:py-4 lg:px-8">
          <Link to="/" className="flex items-baseline gap-2 text-forest" aria-label="ANDAAZ SE home">
            <span className="font-display text-2xl font-semibold tracking-tight">ANDAAZ</span>
            <span className="rounded-full bg-sage px-2 py-0.5 text-[10px] font-semibold tracking-[0.2em] text-forest/80">SE</span>
          </Link>
          <div className="flex flex-wrap items-center gap-2 sm:gap-3">
            <nav aria-label="Primary" className="flex items-center gap-1">
              <NavLink to="/app" end className={navLinkClass}>{t("My cookbook", " ")}</NavLink>
              <NavLink to="/new" className={navLinkClass}>{t("New recipe", " ")}</NavLink>
            </nav>
            <div className="flex items-center rounded-full border border-line bg-white p-0.5 text-xs" aria-label="Language">
              <button type="button" onClick={() => setLocale("en")} className={`min-h-9 rounded-full px-2.5 font-medium transition-colors sm:px-3 ${locale === "en" ? "bg-forest text-parchment" : "text-ink-muted hover:text-ink"}`} aria-pressed={locale === "en"}>EN</button>
              <button type="button" onClick={() => setLocale("hi")} className={`min-h-9 rounded-full px-2.5 font-medium transition-colors sm:px-3 ${locale === "hi" ? "bg-forest text-parchment" : "text-ink-muted hover:text-ink"}`} aria-pressed={locale === "hi"}>HI</button>
            </div>
          </div>
        </div>
      </header>
      <main id="main-content" className="mx-auto w-full max-w-content px-4 py-8 sm:px-6 lg:px-8">
        <Outlet />
      </main>
      <footer className="border-t border-line/70">
        <div className="mx-auto flex max-w-content flex-col gap-2 px-4 py-6 text-sm text-ink-muted sm:flex-row sm:items-center sm:justify-between sm:px-6 lg:px-8">
          <p className="font-display text-base text-forest">{t("Every recipe has a story.", "Every recipe has a story.")}</p>
          <p>{t("Evidence-backed recipes. Never guessed measurements.", "Evidence-backed recipes. Never guessed measurements.")}</p>
        </div>
      </footer>
    </div>
  );
}
