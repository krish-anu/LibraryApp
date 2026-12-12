"use client";

import { useDeferredValue, useState } from "react";
import { Info, Search } from "lucide-react";
import { formatUtcDateTime } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { toIso } from "@/components/monitoring/audit-filters";
import {
  EmptyState,
  ErrorBanner,
  LoadingState,
  Pagination,
  Panel,
  RefreshInfo,
  type Paginated,
} from "@/components/monitoring/shared";
import { buildQuery, useMonitoringData } from "@/components/monitoring/use-monitoring-data";

const LIMIT = 50;
const inputClass =
  "rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500";

interface SystemLogEntry {
  id: string;
  occurred_at: string;
  level: string;
  logger: string;
  message: string;
  event: string | null;
  request_id: string | null;
  user_id: string | null;
  method: string | null;
  path: string | null;
  status_code: number | null;
  exception_type: string | null;
  instance: string | null;
}

function LevelBadge({ level }: { level: string }) {
  const variant = level === "CRITICAL" || level === "ERROR" ? "danger" : level === "WARNING" ? "warning" : "default";
  return <Badge variant={variant}>{level}</Badge>;
}

export default function SystemLogsPage() {
  const [level, setLevel] = useState("");
  const [search, setSearch] = useState("");
  const [requestId, setRequestId] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [page, setPage] = useState(1);
  const deferredSearch = useDeferredValue(search.trim());
  const deferredRequest = useDeferredValue(requestId.trim());

  const url = `/api/monitoring/system-logs${buildQuery({
    level,
    search: deferredSearch,
    request_id: deferredRequest,
    date_from: toIso(dateFrom),
    date_to: toIso(dateTo),
    page,
    limit: LIMIT,
  })}`;
  const { data, loading, error, lastUpdated, reload } = useMonitoringData<Paginated<SystemLogEntry>>(url, {
    refreshMs: 30_000,
  });
  const update = (setter: (value: string) => void) => (value: string) => {
    setter(value);
    setPage(1);
  };

  return (
    <div className="space-y-4">
      <div className="flex items-start gap-2 rounded-lg border border-blue-100 bg-blue-50 px-4 py-3 text-sm text-blue-900">
        <Info className="mt-0.5 h-4 w-4 shrink-0" />
        <p>
          Warnings and errors from the API (rate-limited, already redacted). Full request logs and stack
          traces are written as structured JSON to the server&apos;s standard output; use the request ID to
          correlate them.
        </p>
      </div>
      <ErrorBanner message={error} onRetry={reload} />
      <Panel
        title="System logs"
        actions={<RefreshInfo lastUpdated={lastUpdated} onRefresh={reload} loading={loading} />}
      >
        <div className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-2 lg:grid-cols-5">
          <div className="relative lg:col-span-2">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
            <input
              type="search"
              aria-label="Search system logs"
              placeholder="Search message, logger, path…"
              value={search}
              onChange={(event) => update(setSearch)(event.target.value)}
              className={`${inputClass} w-full pl-10`}
            />
          </div>
          <select aria-label="Level" value={level} onChange={(e) => update(setLevel)(e.target.value)} className={inputClass}>
            <option value="">Warnings &amp; errors</option>
            <option value="WARNING">Warning</option>
            <option value="ERROR">Error</option>
            <option value="CRITICAL">Critical</option>
          </select>
          <input
            aria-label="Request ID"
            placeholder="Request ID"
            value={requestId}
            onChange={(event) => update(setRequestId)(event.target.value)}
            className={inputClass}
          />
          <div className="flex gap-2">
            <input
              type="datetime-local"
              aria-label="From"
              value={dateFrom}
              onChange={(event) => update(setDateFrom)(event.target.value)}
              className={`${inputClass} w-full`}
            />
            <input
              type="datetime-local"
              aria-label="To"
              value={dateTo}
              onChange={(event) => update(setDateTo)(event.target.value)}
              className={`${inputClass} w-full`}
            />
          </div>
        </div>
        <div className="border-t border-gray-100">
          {loading && !data ? (
            <LoadingState />
          ) : data && data.data.length ? (
            <ul className="divide-y divide-gray-100">
              {data.data.map((entry) => (
                <li key={entry.id} className="space-y-1 px-4 py-3">
                  <div className="flex flex-wrap items-center gap-2 text-xs text-gray-500">
                    <LevelBadge level={entry.level} />
                    <span>{formatUtcDateTime(entry.occurred_at)}</span>
                    <span className="font-mono">{entry.logger}</span>
                    {entry.event && <span className="font-mono text-gray-700">{entry.event}</span>}
                    {entry.instance && <span>instance {entry.instance}</span>}
                  </div>
                  <p className="break-words text-sm text-gray-900">{entry.message}</p>
                  <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-gray-500">
                    {entry.method && entry.path && (
                      <span className="font-mono">
                        {entry.method} {entry.path}
                        {entry.status_code ? ` → ${entry.status_code}` : ""}
                      </span>
                    )}
                    {entry.exception_type && <span>Exception: {entry.exception_type}</span>}
                    {entry.request_id && (
                      <button
                        type="button"
                        className="font-mono text-blue-600 hover:underline"
                        onClick={() => update(setRequestId)(entry.request_id ?? "")}
                      >
                        request {entry.request_id}
                      </button>
                    )}
                    {entry.user_id && <span>user {entry.user_id}</span>}
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState message="No system log events match these filters" />
          )}
        </div>
        {data && <Pagination page={page} limit={LIMIT} total={data.totalCount} onPage={setPage} />}
      </Panel>
    </div>
  );
}
