"use client";

import { useState } from "react";
import { Info } from "lucide-react";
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

const LIMIT = 20;
const LOGIN_ACTIONS = [
  { action: "auth.login", description: "Successful sign-in" },
  { action: "auth.login_failed", description: "Observed failed sign-in" },
  { action: "auth.logout", description: "Explicit sign-out" },
  { action: "session.expired", description: "Session expired" },
  { action: "session.restored", description: "Session restored after expiry" },
];

export default function LoginHistoryPage() {
  const [filters, setFilters] = useState<AuditFilterState>(EMPTY_AUDIT_FILTERS);
  const [page, setPage] = useState(1);
  const [sessionStatus, setSessionStatus] = useState("");
  const [sessionPage, setSessionPage] = useState(1);

  const params = auditQueryParams(filters);
  const events = useMonitoringData<Paginated<AuditEntry>>(
    `/api/monitoring/login-history${buildQuery({ ...params, page, limit: LIMIT })}`,
    { refreshMs: 30_000 },
  );
  const sessions = useMonitoringData<Paginated<SessionEntry>>(
    `/api/monitoring/sessions${buildQuery({
      status: sessionStatus,
      platform: filters.platform,
      user_role: filters.user_role,
      date_from: params.date_from,
      date_to: params.date_to,
      search: params.search,
      sort: "started_at",
      page: sessionPage,
      limit: LIMIT,
    })}`,
    { refreshMs: 30_000 },
  );

  return (
    <div className="space-y-6">
      <div className="flex items-start gap-2 rounded-lg border border-blue-100 bg-blue-50 px-4 py-3 text-sm text-blue-900">
        <Info className="mt-0.5 h-4 w-4 shrink-0" />
        <p>
          Failed sign-ins are shown only where the backend can observe them (credential login API, role
          rejections). Password failures entered directly on the Asgardeo sign-in page are recorded in
          Asgardeo&apos;s own audit logs.
        </p>
      </div>
      <ErrorBanner message={events.error || sessions.error} onRetry={events.reload} />
      <Panel
        title="Sign-in events"
        description="Logins, observed failures, logouts and expirations"
        actions={<RefreshInfo lastUpdated={events.lastUpdated} onRefresh={events.reload} loading={events.loading} />}
      >
        <AuditFilters
          value={filters}
          actions={LOGIN_ACTIONS}
          hide={["resource_type", "sort", "source"]}
          onChange={(next) => {
            setFilters(next);
            setPage(1);
            setSessionPage(1);
          }}
        />
        <div className="border-t border-gray-100">
          {events.loading && !events.data ? (
            <LoadingState />
          ) : events.data?.data.length ? (
            <AuditTable entries={events.data.data} />
          ) : (
            <EmptyState message="No sign-in events match these filters" />
          )}
        </div>
        {events.data && (
          <Pagination page={page} limit={LIMIT} total={events.data.totalCount} onPage={setPage} />
        )}
      </Panel>

      <Panel
        title="Sessions by device"
        description="Every application session, including concurrent devices and expired sessions"
        actions={
          <select
            aria-label="Session status"
            value={sessionStatus}
            onChange={(event) => {
              setSessionStatus(event.target.value);
              setSessionPage(1);
            }}
            className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm"
          >
            <option value="">All sessions</option>
            <option value="active">Active</option>
            <option value="logged_out">Logged out</option>
            <option value="expired">Expired</option>
          </select>
        }
      >
        {sessions.loading && !sessions.data ? (
          <LoadingState />
        ) : sessions.data?.data.length ? (
          <SessionsTable sessions={sessions.data.data} showEnded />
        ) : (
          <EmptyState message="No sessions recorded" />
        )}
        {sessions.data && (
          <Pagination page={sessionPage} limit={LIMIT} total={sessions.data.totalCount} onPage={setSessionPage} />
        )}
      </Panel>
    </div>
  );
}
