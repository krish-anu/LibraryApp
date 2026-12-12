"use client";

import { useEffect } from "react";

const DEFAULT_INTERVAL_MS = 60_000;

/**
 * Keeps the administrator's application session "online" while a dashboard
 * tab is visible. Hidden tabs stop sending heartbeats, so a closed or
 * backgrounded tab naturally becomes "away" and then "offline" on the
 * server without any unload handler. Multiple tabs share one session cookie,
 * and the backend throttles writes, so extra tabs do not multiply DB writes.
 */
export function SessionHeartbeat() {
  useEffect(() => {
    let timer: number | undefined;
    let interval = DEFAULT_INTERVAL_MS;
    let lastSent = 0;
    let inFlight = false;

    const beat = async () => {
      if (inFlight || document.visibilityState !== "visible") return;
      inFlight = true;
      lastSent = Date.now();
      try {
        const response = await fetch("/api/monitoring/heartbeat", {
          method: "POST",
          cache: "no-store",
        });
        if (response.ok) {
          const body = (await response.json().catch(() => ({}))) as {
            nextHeartbeatSeconds?: number;
          };
          if (body.nextHeartbeatSeconds && body.nextHeartbeatSeconds >= 15) {
            interval = body.nextHeartbeatSeconds * 1000;
          }
        }
      } catch {
        // Network failure: the next tick retries; presence degrades to
        // "away"/"offline" on the server, which is the accurate state.
      } finally {
        inFlight = false;
      }
    };

    const schedule = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(async () => {
        await beat();
        schedule();
      }, interval);
    };

    const onVisibility = () => {
      if (document.visibilityState === "visible") {
        if (Date.now() - lastSent > interval / 2) void beat();
        schedule();
      } else {
        window.clearTimeout(timer);
      }
    };

    void beat();
    schedule();
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("online", onVisibility);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("online", onVisibility);
    };
  }, []);

  return null;
}
