"use client";

import { useDeferredValue, useState } from "react";
import { Search } from "lucide-react";
import {
  EmptyState,
  ErrorBanner,
  LoadingState,
  Pagination,
  Panel,
  RefreshInfo,
  type Paginated,
  type SessionEntry,
} from "@/components/monitoring/shared";
import { SessionsTable } from "@/components/monitoring/sessions-table";
import { buildQuery, useMonitoringData } from "@/components/monitoring/use-monitoring-data";

const LIMIT = 25;
const selectClass =
  "rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500";

export default function ActiveUsersPage() {
  const [presence, setPresence] = useState("");
  const [platform, setPlatform] = useState("");
  const [role, setRole] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const deferredSearch = useDeferredValue(search);
  const url = `/api/monitoring/active-users${buildQuery({
    presence,
    platform,
    user_role: role,
    search: deferredSearch.trim(),
    page,
    limit: LIMIT,
  })}`;
  // Presence changes minute-to-minute: poll more often than other views.
  const { data, loading, error, lastUpdated, reload } = useMonitoringData<Paginated<SessionEntry>>(url, {
    refreshMs: 15_000,
  });
  const reset = <T,>(setter: (value: T) => void) => (value: T) => {
    setter(value);
    setPage(1);
  };

  return (
    <div className="space-y-4">
      <ErrorBanner message={error} onRetry={reload} />
      <Panel
        title="Active users"
        description="Signed-in application sessions. Online ≤ 2 min since last heartbeat, away ≤ 5 min, then offline (still signed in)."
        actions={<RefreshInfo lastUpdated={lastUpdated} onRefresh={reload} loading={loading} />}
      >
        <div className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
            <input
              type="search"
              aria-label="Search users"
              placeholder="Search name, email, device…"
              value={search}
              onChange={(event) => reset(setSearch)(event.target.value)}
              className="w-full rounded-lg border border-gray-300 py-2 pl-10 pr-4 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <select aria-label="Online status" value={presence} onChange={(e) => reset(setPresence)(e.target.value)} className={selectClass}>
            <option value="">Any status</option>
            <option value="online">Online</option>
            <option value="away">Away</option>
            <option value="offline">Offline</option>
          </select>
          <select aria-label="Platform" value={platform} onChange={(e) => reset(setPlatform)(e.target.value)} className={selectClass}>
            <option value="">All platforms</option>
            <option value="android">Android</option>
            <option value="ios">iOS</option>
            <option value="web">Web</option>
          </select>
          <select aria-label="Role" value={role} onChange={(e) => reset(setRole)(e.target.value)} className={selectClass}>
            <option value="">All roles</option>
            <option value="admin">Admin</option>
            <option value="member">Member</option>
          </select>
        </div>
        <div className="border-t border-gray-100">
          {loading && !data ? (
            <LoadingState />
          ) : data && data.data.length ? (
            <SessionsTable sessions={data.data} />
          ) : (
            <EmptyState message="No signed-in sessions match these filters" />
          )}
        </div>
        {data && <Pagination page={page} limit={LIMIT} total={data.totalCount} onPage={setPage} />}
      </Panel>
    </div>
  );
}
