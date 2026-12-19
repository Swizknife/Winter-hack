/* eslint-disable react-refresh/only-export-components */
import { createContext, useContext, useEffect, useMemo, useState } from "react";

type Locale = "en" | "hi";
type Ctx = { locale: Locale; setLocale: (l: Locale) => void; t: (en: string, hi: string) => string };
const LocaleContext = createContext<Ctx | null>(null);

export function LocaleProvider({ children }: { children: React.ReactNode }) {
  const [locale, setLocale] = useState<Locale>(() => (localStorage.getItem("andaaz_locale") as Locale) || "en");
  useEffect(() => { localStorage.setItem("andaaz_locale", locale); document.documentElement.lang = locale === "hi" ? "hi" : "en"; }, [locale]);
  const value = useMemo(() => ({ locale, setLocale, t: (en: string, hi: string) => (locale === "hi" ? hi : en) }), [locale]);
  return <LocaleContext.Provider value={value}>{children}</LocaleContext.Provider>;
}
export function useLocale() {
  const v = useContext(LocaleContext);
  if (!v) throw new Error("useLocale must be used within LocaleProvider");
  return v;
}
