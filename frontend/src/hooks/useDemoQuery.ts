import { useEffect, useState } from "react";
import { subscribeDemo } from "../mocks/mockApi";

export function useDemoQuery<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<Error | null>(null);
  useEffect(() => {
    let alive = true;
    const run = () => {
      setLoading((v) => (data === null ? true : v));
      fn().then((d) => { if (alive) { setData(d); setError(null); setLoading(false); } })
        .catch((e: Error) => { if (alive) { setError(e); setLoading(false); } });
    };
    run();
    const unsub = subscribeDemo(run);
    return () => { alive = false; unsub(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return { data, loading, error, refetch: () => fn().then(setData) };
}
