"use client";

import { Suspense, useDeferredValue, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Search, UserRound, X } from "lucide-react";
import {
  AuditFilters,
  EMPTY_AUDIT_FILTERS,
  auditQueryParams,
  type AuditFilterState,
} from "@/components/monitoring/audit-filters";
import {
  AuditTable,
  type AuditEntry,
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

interface UserOption {
  id: string;
  name: string;
  email: string;
  member_id?: string | null;
  role?: string | null;
}

function UserPicker({ onSelect }: { onSelect: (user: UserOption) => void }) {
  const [term, setTerm] = useState("");
  const deferred = useDeferredValue(term.trim());
  const [results, setResults] = useState<UserOption[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    if (deferred.length < 2) return;
    const controller = new AbortController();
    fetch(`/api/users${buildQuery({ search: deferred, limit: 10 })}`, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error("Unable to search users");
        const body = (await response.json()) as { data?: UserOption[] };
        setResults(body.data ?? []);
        setError("");
      })
      .catch((reason: unknown) => {
        if (reason instanceof DOMException && reason.name === "AbortError") return;
        setError("Unable to search users");
      });
    return () => controller.abort();
  }, [deferred]);

  const visible = deferred.length >= 2 ? results : [];

  return (
    <div className="space-y-3 p-4">
      <div className="relative max-w-xl">
        <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
        <input
          type="search"
          aria-label="Find a user"
          placeholder="Search by name, email or member ID (min. 2 characters)"
          value={term}
          onChange={(event) => setTerm(event.target.value)}
          className="w-full rounded-lg border border-gray-300 py-2 pl-10 pr-4 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
        />
      </div>
      {error && <p className="text-sm text-red-600">{error}</p>}
      {visible.length > 0 && (
        <ul className="max-w-xl divide-y divide-gray-100 rounded-lg border border-gray-200">
          {visible.map((user) => (
            <li key={user.id}>
              <button
                type="button"
                onClick={() => onSelect(user)}
                className="flex w-full items-center gap-3 px-4 py-2 text-left hover:bg-gray-50"
              >
                <UserRound className="h-4 w-4 text-gray-400" />
                <span className="text-sm">
                  <span className="font-medium text-gray-900">{user.name}</span>
                  <span className="ml-2 text-gray-500">{user.email}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {deferred.length >= 2 && visible.length === 0 && !error && (
        <p className="text-sm text-gray-500">No matching users.</p>
      )}
    </div>
  );
}

function UserActivity() {
  const searchParams = useSearchParams();
  const initialId = searchParams.get("user_id");
  const [user, setUser] = useState<UserOption | null>(
    initialId ? { id: initialId, name: initialId, email: "" } : null,
  );
  const [filters, setFilters] = useState<AuditFilterState>(EMPTY_AUDIT_FILTERS);
  const [page, setPage] = useState(1);
  const deferredFilters = useDeferredValue(filters);
  const params = auditQueryParams(deferredFilters);

  // Viewing a user's history is itself audited by the backend, so this view
  // deliberately does not auto-poll; use the refresh button instead.
  const activity = useMonitoringData<Paginated<AuditEntry>>(
    user
      ? `/api/monitoring/users/${encodeURIComponent(user.id)}/activity${buildQuery({ ...params, page, limit: LIMIT })}`
      : null,
  );
  const sessions = useMonitoringData<Paginated<SessionEntry>>(
    user ? `/api/monitoring/sessions${buildQuery({ user_id: user.id, sort: "started_at", limit: 10 })}` : null,
  );

  const choose = (next: UserOption | null) => {
    setUser(next);
    setPage(1);
    setFilters(EMPTY_AUDIT_FILTERS);
  };

  if (!user) {
    return (
      <Panel
        title="User activity history"
        description="Pick a user to see everything they did and everything done to their account"
      >
        <UserPicker onSelect={choose} />
      </Panel>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-gray-200 bg-white px-4 py-3">
        <div>
          <p className="font-medium text-gray-900">{user.name}</p>
          <p className="text-sm text-gray-500">{user.email || user.id}</p>
        </div>
        <button
          type="button"
          onClick={() => choose(null)}
          className="inline-flex items-center gap-1 rounded-lg border border-gray-300 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50"
        >
          <X className="h-4 w-4" /> Change user
        </button>
      </div>
      <ErrorBanner message={activity.error || sessions.error} onRetry={activity.reload} />
      <Panel
        title="Recent sessions"
        actions={<RefreshInfo lastUpdated={sessions.lastUpdated} onRefresh={sessions.reload} loading={sessions.loading} />}
      >
        {sessions.loading && !sessions.data ? (
          <LoadingState />
        ) : sessions.data?.data.length ? (
          <SessionsTable sessions={sessions.data.data} showEnded showUser={false} />
        ) : (
          <EmptyState message="No sessions recorded for this user" />
        )}
      </Panel>
      <Panel
        title="Activity timeline"
        description="Actions performed by this user and actions affecting their account, newest first"
        actions={<RefreshInfo lastUpdated={activity.lastUpdated} onRefresh={activity.reload} loading={activity.loading} />}
      >
        <AuditFilters
          value={filters}
          hide={["user_role"]}
          onChange={(next) => {
            setFilters(next);
            setPage(1);
          }}
        />
        <div className="border-t border-gray-100">
          {activity.loading && !activity.data ? (
            <LoadingState />
          ) : activity.data?.data.length ? (
            <AuditTable entries={activity.data.data} />
          ) : (
            <EmptyState message="No recorded activity for this user" />
          )}
        </div>
        {activity.data && (
          <Pagination page={page} limit={LIMIT} total={activity.data.totalCount} onPage={setPage} />
        )}
      </Panel>
    </div>
  );
}

export default function UserActivityPage() {
  return (
    <Suspense fallback={<LoadingState />}>
      <UserActivity />
    </Suspense>
  );
}
