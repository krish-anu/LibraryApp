"use client";

import { Suspense, useDeferredValue, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Download } from "lucide-react";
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
} from "@/components/monitoring/shared";
import { buildQuery, useMonitoringData } from "@/components/monitoring/use-monitoring-data";

const LIMIT = 25;

function ActivityLogs() {
  const searchParams = useSearchParams();
  const [filters, setFilters] = useState<AuditFilterState>(() => ({
    ...EMPTY_AUDIT_FILTERS,
    user_role: searchParams.get("user_role") || "",
    action: searchParams.get("action") || "",
  }));
  const [page, setPage] = useState(1);
  const deferred = useDeferredValue(filters);
  const params = useMemo(() => auditQueryParams(deferred), [deferred]);
  const url = `/api/monitoring/audit-logs${buildQuery({ ...params, page, limit: LIMIT })}`;
  const { data, loading, error, lastUpdated, reload } = useMonitoringData<Paginated<AuditEntry>>(url, {
    refreshMs: 30_000,
  });

  const exportUrl = `/api/monitoring/audit-logs/export${buildQuery({
    ...params,
    sort: undefined,
    order: undefined,
  })}`;

  return (
    <div className="space-y-4">
      <ErrorBanner message={error} onRetry={reload} />
      <Panel
        title="Activity logs"
        description="Every audited business, security and administrative event"
        actions={
          <div className="flex flex-wrap items-center gap-3">
            <RefreshInfo lastUpdated={lastUpdated} onRefresh={reload} loading={loading} />
            <a
              href={exportUrl}
              download
              className="inline-flex items-center rounded-lg bg-[#1E3A5F] px-3 py-1.5 text-sm font-medium text-white hover:bg-[#2A4A6F]"
            >
              <Download className="mr-1 h-4 w-4" />
              Export CSV
            </a>
          </div>
        }
      >
        <AuditFilters
          value={filters}
          onChange={(next) => {
            setFilters(next);
            setPage(1);
          }}
        />
        <div className="border-t border-gray-100">
          {loading && !data ? (
            <LoadingState />
          ) : data && data.data.length ? (
            <AuditTable entries={data.data} />
          ) : (
            <EmptyState message="No audit events match these filters" />
          )}
        </div>
        {data && <Pagination page={page} limit={LIMIT} total={data.totalCount} onPage={setPage} />}
      </Panel>
    </div>
  );
}

export default function ActivityLogsPage() {
  return (
    <Suspense fallback={<LoadingState />}>
      <ActivityLogs />
    </Suspense>
  );
}
