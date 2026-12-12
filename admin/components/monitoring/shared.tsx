"use client";

import { useState, type ReactNode } from "react";
import {
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  Inbox,
  RefreshCw,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { formatUtcDateTime } from "@/lib/utils";
import { useMonitoringData } from "./use-monitoring-data";

export interface Paginated<T> {
  data: T[];
  totalCount: number;
  pagination?: { page: number; limit: number; total: number };
}

export interface AuditEntry {
  id: string;
  occurred_at: string;
  user_id: string | null;
  user_role: string | null;
  actor_name: string | null;
  user_name?: string | null;
  user_email?: string | null;
  subject_name?: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  subject_user_id: string | null;
  description: string;
  status: "success" | "failure";
  failure_reason: string | null;
  source: string;
  platform: string | null;
  session_id: string | null;
  request_id: string | null;
  has_changes?: boolean;
  ip_address?: string | null;
  previous_values?: Record<string, unknown> | null;
  new_values?: Record<string, unknown> | null;
  metadata?: Record<string, unknown>;
}

export interface SessionEntry {
  id: string;
  user_id: string;
  user_name: string | null;
  user_email: string | null;
  user_role: string | null;
  app_source: string;
  platform: string;
  device_name: string | null;
  device_model: string | null;
  os_version: string | null;
  app_version: string | null;
  status: "active" | "logged_out" | "expired";
  presence: "online" | "away" | "offline" | "logged_out" | "expired";
  started_at: string;
  last_seen_at: string;
  ended_at: string | null;
  end_reason: string | null;
  duration_seconds: number;
}

export function formatDuration(totalSeconds: number) {
  const seconds = Math.max(0, Math.floor(totalSeconds));
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (days) return `${days}d ${hours}h`;
  if (hours) return `${hours}h ${minutes}m`;
  if (minutes) return `${minutes}m`;
  return `${seconds}s`;
}

export function timeAgo(value?: string | null) {
  if (!value) return "-";
  const hasTz = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value);
  const date = new Date(hasTz ? value : `${value}Z`);
  const diff = (Date.now() - date.getTime()) / 1000;
  if (Number.isNaN(diff)) return "-";
  if (diff < 60) return "just now";
  return `${formatDuration(diff)} ago`;
}

/** Snapshot name at event time, else the user's current profile, else ID. */
export function actorLabel(entry: AuditEntry) {
  if (!entry.user_id) return entry.actor_name || "System";
  return entry.actor_name || entry.user_name || entry.user_email || "Unknown user";
}

export function StatusBadge({ status }: { status: string }) {
  return (
    <Badge variant={status === "success" ? "success" : "danger"}>
      {status === "success" ? "Success" : "Failure"}
    </Badge>
  );
}

const PRESENCE_VARIANT = {
  online: "success",
  away: "warning",
  offline: "default",
  logged_out: "info",
  expired: "danger",
} as const;

export function PresenceBadge({ presence }: { presence: SessionEntry["presence"] }) {
  const label = presence.replace("_", " ");
  return (
    <Badge variant={PRESENCE_VARIANT[presence] ?? "default"} className="capitalize">
      <span
        aria-hidden="true"
        className={`mr-1.5 inline-block h-2 w-2 rounded-full ${
          presence === "online"
            ? "bg-green-500"
            : presence === "away"
              ? "bg-yellow-500"
              : "bg-gray-400"
        }`}
      />
      {label}
    </Badge>
  );
}

export function RoleBadge({ role }: { role: string | null }) {
  if (!role) return <span className="text-gray-400">-</span>;
  return (
    <Badge variant={role === "admin" ? "info" : "default"} className="capitalize">
      {role}
    </Badge>
  );
}

export function Panel({
  title,
  description,
  actions,
  children,
}: {
  title?: string;
  description?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="rounded-xl border border-gray-100 bg-white shadow-sm">
      {(title || actions) && (
        <div className="flex flex-col gap-3 border-b border-gray-100 p-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            {title && <h2 className="text-lg font-semibold text-gray-900">{title}</h2>}
            {description && <p className="mt-1 text-sm text-gray-500">{description}</p>}
          </div>
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

export function LoadingState() {
  return (
    <div className="flex justify-center px-6 py-12" role="status" aria-label="Loading">
      <div className="h-8 w-8 animate-spin rounded-full border-b-2 border-[#1E3A5F]" />
    </div>
  );
}

export function EmptyState({ message }: { message: string }) {
  return (
    <div className="px-6 py-14 text-center text-gray-500">
      <Inbox className="mx-auto mb-4 h-12 w-12 text-gray-300" />
      <p>{message}</p>
    </div>
  );
}

export function ErrorBanner({ message, onRetry }: { message: string; onRetry?: () => void }) {
  if (!message) return null;
  return (
    <div
      role="alert"
      className="mb-4 flex items-center justify-between gap-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900"
    >
      <span className="flex items-center gap-2">
        <AlertTriangle className="h-4 w-4" />
        {message}
      </span>
      {onRetry && (
        <button type="button" onClick={onRetry} className="font-medium underline">
          Retry
        </button>
      )}
    </div>
  );
}

export function RefreshInfo({
  lastUpdated,
  onRefresh,
  loading,
}: {
  lastUpdated: Date | null;
  onRefresh: () => void;
  loading?: boolean;
}) {
  return (
    <div className="flex items-center gap-3 text-xs text-gray-500">
      {lastUpdated && <span>Updated {lastUpdated.toLocaleTimeString()}</span>}
      <Button type="button" variant="secondary" size="sm" onClick={onRefresh} disabled={loading}>
        <RefreshCw className="mr-1 h-4 w-4" />
        Refresh
      </Button>
    </div>
  );
}

export function Pagination({
  page,
  limit,
  total,
  onPage,
}: {
  page: number;
  limit: number;
  total: number;
  onPage: (page: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / limit));
  return (
    <div className="flex items-center justify-between border-t border-gray-100 px-4 py-3 text-sm text-gray-600">
      <span>
        {total === 0
          ? "No results"
          : `Showing ${(page - 1) * limit + 1}–${Math.min(page * limit, total)} of ${total}`}
      </span>
      <div className="flex items-center gap-2">
        <Button
          type="button"
          variant="secondary"
          size="sm"
          aria-label="Previous page"
          disabled={page <= 1}
          onClick={() => onPage(page - 1)}
        >
          <ChevronLeft className="h-4 w-4" />
        </Button>
        <span>
          Page {page} of {pages}
        </span>
        <Button
          type="button"
          variant="secondary"
          size="sm"
          aria-label="Next page"
          disabled={page >= pages}
          onClick={() => onPage(page + 1)}
        >
          <ChevronRight className="h-4 w-4" />
        </Button>
      </div>
    </div>
  );
}

function JsonBlock({ value }: { value: unknown }) {
  if (value === null || value === undefined || (typeof value === "object" && !Object.keys(value as object).length)) {
    return <p className="text-sm text-gray-400">None</p>;
  }
  return (
    <pre className="max-h-64 overflow-auto rounded-lg bg-gray-50 p-3 text-xs text-gray-800">
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

function DetailRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-3 gap-2 py-1.5 text-sm">
      <dt className="text-gray-500">{label}</dt>
      <dd className="col-span-2 break-all text-gray-900">{children || "-"}</dd>
    </div>
  );
}

export function AuditDetailModal({ id, onClose }: { id: string | null; onClose: () => void }) {
  const { data, loading, error } = useMonitoringData<{ data: AuditEntry }>(
    id ? `/api/monitoring/audit-logs/${encodeURIComponent(id)}` : null,
  );
  const entry = data?.data;
  return (
    <Modal isOpen={Boolean(id)} onClose={onClose} title="Audit event details" size="xl">
      {loading ? (
        <LoadingState />
      ) : error ? (
        <ErrorBanner message={error} />
      ) : entry ? (
        <div className="space-y-4">
          <dl className="divide-y divide-gray-100">
            <DetailRow label="Event ID">{entry.id}</DetailRow>
            <DetailRow label="Time">{formatUtcDateTime(entry.occurred_at)}</DetailRow>
            <DetailRow label="Action">
              <code>{entry.action}</code>
            </DetailRow>
            <DetailRow label="Status">
              <StatusBadge status={entry.status} />
            </DetailRow>
            {entry.failure_reason && <DetailRow label="Failure reason">{entry.failure_reason}</DetailRow>}
            <DetailRow label="Description">{entry.description}</DetailRow>
            <DetailRow label="User">
              {actorLabel(entry)} {entry.user_id ? `(${entry.user_id})` : ""}
            </DetailRow>
            <DetailRow label="Role">{entry.user_role}</DetailRow>
            <DetailRow label="Resource">
              {entry.resource_type}
              {entry.resource_id ? ` · ${entry.resource_id}` : ""}
            </DetailRow>
            {entry.subject_user_id && (
              <DetailRow label="Affected user">
                {entry.subject_name ? `${entry.subject_name} (${entry.subject_user_id})` : entry.subject_user_id}
              </DetailRow>
            )}
            <DetailRow label="Source / platform">
              {entry.source} / {entry.platform || "-"}
            </DetailRow>
            <DetailRow label="Session">{entry.session_id}</DetailRow>
            <DetailRow label="Request ID">{entry.request_id}</DetailRow>
            <DetailRow label="IP address">{entry.ip_address}</DetailRow>
          </dl>
          <div className="grid gap-4 md:grid-cols-2">
            <div>
              <h3 className="mb-2 text-sm font-semibold text-gray-700">Previous values</h3>
              <JsonBlock value={entry.previous_values} />
            </div>
            <div>
              <h3 className="mb-2 text-sm font-semibold text-gray-700">Updated values</h3>
              <JsonBlock value={entry.new_values} />
            </div>
          </div>
          <div>
            <h3 className="mb-2 text-sm font-semibold text-gray-700">Metadata</h3>
            <JsonBlock value={entry.metadata} />
          </div>
        </div>
      ) : null}
    </Modal>
  );
}

export function AuditTable({
  entries,
  showUser = true,
}: {
  entries: AuditEntry[];
  showUser?: boolean;
}) {
  const [selected, setSelected] = useState<string | null>(null);
  const th = "px-4 py-3 text-left text-xs font-medium uppercase tracking-wider text-gray-500";
  return (
    <>
      <div className="divide-y divide-gray-200 md:hidden">
        {entries.map((entry) => (
          <button
            type="button"
            key={entry.id}
            onClick={() => setSelected(entry.id)}
            className="block w-full space-y-2 p-4 text-left hover:bg-gray-50"
          >
            <div className="flex items-center justify-between gap-3">
              <code className="text-sm font-medium text-gray-900">{entry.action}</code>
              <StatusBadge status={entry.status} />
            </div>
            <p className="text-sm text-gray-600">{entry.description}</p>
            <p className="text-xs text-gray-400">
              {formatUtcDateTime(entry.occurred_at)} · {actorLabel(entry)}
            </p>
          </button>
        ))}
      </div>
      <div className="hidden overflow-x-auto md:block">
        <table className="w-full">
          <thead className="border-b border-gray-200 bg-gray-50">
            <tr>
              <th className={th}>Timestamp</th>
              {showUser && <th className={th}>User</th>}
              {showUser && <th className={th}>Role</th>}
              <th className={th}>Action</th>
              <th className={th}>Resource</th>
              <th className={th}>Description</th>
              <th className={th}>Status</th>
              <th className={th}>Platform</th>
              <th className={th}>
                <span className="sr-only">Details</span>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200 bg-white">
            {entries.map((entry) => (
              <tr key={entry.id} className="hover:bg-gray-50">
                <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600">
                  {formatUtcDateTime(entry.occurred_at)}
                </td>
                {showUser && (
                  <td className="px-4 py-3 text-sm">
                    <p className="font-medium text-gray-900">{actorLabel(entry)}</p>
                    {entry.user_id && <p className="max-w-[12rem] truncate text-xs text-gray-500">{entry.user_id}</p>}
                  </td>
                )}
                {showUser && (
                  <td className="px-4 py-3">
                    <RoleBadge role={entry.user_role} />
                  </td>
                )}
                <td className="px-4 py-3">
                  <code className="text-xs text-gray-800">{entry.action}</code>
                </td>
                <td className="px-4 py-3 text-sm text-gray-600">
                  <p className="capitalize">{entry.resource_type.replace("_", " ")}</p>
                  {entry.resource_id && (
                    <p className="max-w-[10rem] truncate text-xs text-gray-400">{entry.resource_id}</p>
                  )}
                </td>
                <td className="max-w-xs px-4 py-3 text-sm text-gray-700">
                  <p className="line-clamp-2">{entry.description}</p>
                  {entry.failure_reason && (
                    <p className="line-clamp-1 text-xs text-red-600">{entry.failure_reason}</p>
                  )}
                </td>
                <td className="px-4 py-3">
                  <StatusBadge status={entry.status} />
                </td>
                <td className="px-4 py-3 text-sm capitalize text-gray-600">
                  {entry.platform || entry.source}
                </td>
                <td className="px-4 py-3 text-right">
                  <Button type="button" variant="ghost" size="sm" onClick={() => setSelected(entry.id)}>
                    Details
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <AuditDetailModal id={selected} onClose={() => setSelected(null)} />
    </>
  );
}
