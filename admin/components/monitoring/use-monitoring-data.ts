"use client";

import { useCallback, useEffect, useRef, useState } from "react";

interface Options {
  /** Poll interval in ms; polling pauses while the tab is hidden. */
  refreshMs?: number;
  enabled?: boolean;
}

export function useMonitoringData<T>(url: string | null, options: Options = {}) {
  const { refreshMs, enabled = true } = options;
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const controller = useRef<AbortController | null>(null);

  const load = useCallback(
    async (background = false) => {
      if (!url || !enabled) {
        setLoading(false);
        return;
      }
      controller.current?.abort();
      const current = new AbortController();
      controller.current = current;
      if (!background) setLoading(true);
      try {
        const response = await fetch(url, { signal: current.signal, cache: "no-store" });
        const json = await response.json().catch(() => ({}));
        if (!response.ok) {
          setError(
            response.status === 403
              ? "You do not have permission to view monitoring data."
              : json.error || "Unable to load monitoring data.",
          );
          return;
        }
        setError("");
        setData(json as T);
        setLastUpdated(new Date());
      } catch (err) {
        if ((err as Error).name !== "AbortError") {
          setError("Unable to reach the server. Retrying automatically.");
        }
      } finally {
        if (controller.current === current) setLoading(false);
      }
    },
    [url, enabled],
  );

  useEffect(() => {
    load();
    return () => controller.current?.abort();
  }, [load]);

  useEffect(() => {
    if (!refreshMs || !enabled) return;
    const tick = () => {
      if (document.visibilityState === "visible") load(true);
    };
    const timer = window.setInterval(tick, refreshMs);
    const onVisible = () => {
      if (document.visibilityState === "visible") load(true);
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [refreshMs, enabled, load]);

  return { data, loading, error, lastUpdated, reload: () => load() };
}

export function buildQuery(params: Record<string, string | number | undefined | null>) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}
