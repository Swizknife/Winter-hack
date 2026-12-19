import { AppRouter } from "./router";
import { LocaleProvider } from "./locale";

export function App() {
  return (
    <LocaleProvider>
      <AppRouter />
    </LocaleProvider>
  );
}
