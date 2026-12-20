import { useEffect, useState } from "react";

type Status<T> =
  | { kind: "loading" }
  | { kind: "error"; error: unknown }
  | { kind: "ready"; data: T };

export function useFetched<T>(fn: () => Promise<T>, deps: unknown[] = []): Status<T> {
  const [s, setS] = useState<Status<T>>({ kind: "loading" });
  useEffect(() => {
    let cancelled = false;
    setS({ kind: "loading" });
    fn()
      .then((data) => !cancelled && setS({ kind: "ready", data }))
      .catch((error) => !cancelled && setS({ kind: "error", error }));
    return () => {
      cancelled = true;
    };
  },
  // biome-ignore lint/correctness/useExhaustiveDependencies: callers own the dependency list (`deps`); `fn` is a fresh closure each render, so listing it would refetch on every render.
  deps);
  return s;
}
