"use client";

import { Search } from "lucide-react";
import { useMonitoringData } from "./use-monitoring-data";

export interface AuditFilterState {
  search: string;
  action: string;
  user_role: string;
  status: string;
  source: string;
  platform: string;
  resource_type: string;
  date_from: string;
  date_to: string;
  sort: string;
  order: string;
}

export const EMPTY_AUDIT_FILTERS: AuditFilterState = {
  search: "",
  action: "",
  user_role: "",
  status: "",
  source: "",
  platform: "",
  resource_type: "",
  date_from: "",
  date_to: "",
  sort: "occurred_at",
  order: "desc",
};

const RESOURCE_TYPES = [
  "auth", "session", "user", "book", "category", "blog", "video", "loan",
  "reservation", "fine", "favorite", "notification", "device_token",
  "settings", "content_sync", "audit_log", "api",
];

const selectClass =
  "rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500";

/** Convert a local datetime-local input value to an ISO UTC string. */
export function toIso(value: string) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : date.toISOString();
}

export function auditQueryParams(filters: AuditFilterState) {
  return {
    search: filters.search.trim(),
    action: filters.action,
    user_role: filters.user_role,
    status: filters.status,
    source: filters.source,
    platform: filters.platform,
    resource_type: filters.resource_type,
    date_from: toIso(filters.date_from),
    date_to: toIso(filters.date_to),
    sort: filters.sort,
    order: filters.order,
  };
}

export function AuditFilters({
  value,
  onChange,
  actions,
  hide = [],
}: {
  value: AuditFilterState;
  onChange: (next: AuditFilterState) => void;
  actions?: { action: string; description: string }[];
  hide?: (keyof AuditFilterState)[];
}) {
  const catalog = useMonitoringData<{ data: { action: string; description: string }[] }>(
    actions ? null : "/api/monitoring/events",
  );
  const actionOptions = actions ?? catalog.data?.data ?? [];
  const set = (key: keyof AuditFilterState) => (
    event: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>,
  ) => onChange({ ...value, [key]: event.target.value });
  const show = (key: keyof AuditFilterState) => !hide.includes(key);

  return (
    <div className="grid grid-cols-1 gap-3 p-4 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-6">
      {show("search") && (
        <div className="relative sm:col-span-2">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
          <input
            type="search"
            aria-label="Search activity"
            placeholder="Search description, user, resource…"
            value={value.search}
            onChange={set("search")}
            className="w-full rounded-lg border border-gray-300 py-2 pl-10 pr-4 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
        </div>
      )}
      {show("action") && (
        <select aria-label="Action" value={value.action} onChange={set("action")} className={selectClass}>
          <option value="">All actions</option>
          {actionOptions.map((item) => (
            <option key={item.action} value={item.action} title={item.description}>
              {item.action}
            </option>
          ))}
        </select>
      )}
      {show("user_role") && (
        <select aria-label="Role" value={value.user_role} onChange={set("user_role")} className={selectClass}>
          <option value="">All roles</option>
          <option value="admin">Admin</option>
          <option value="member">Member</option>
          <option value="user">Other user</option>
          <option value="system">System</option>
        </select>
      )}
      {show("status") && (
        <select aria-label="Status" value={value.status} onChange={set("status")} className={selectClass}>
          <option value="">Any status</option>
          <option value="success">Success</option>
          <option value="failure">Failure</option>
        </select>
      )}
      {show("resource_type") && (
        <select aria-label="Resource" value={value.resource_type} onChange={set("resource_type")} className={selectClass}>
          <option value="">All resources</option>
          {RESOURCE_TYPES.map((type) => (
            <option key={type} value={type}>
              {type.replace("_", " ")}
            </option>
          ))}
        </select>
      )}
      {show("platform") && (
        <select aria-label="Platform" value={value.platform} onChange={set("platform")} className={selectClass}>
          <option value="">All platforms</option>
          <option value="android">Android</option>
          <option value="ios">iOS</option>
          <option value="web">Web</option>
        </select>
      )}
      {show("source") && (
        <select aria-label="Source" value={value.source} onChange={set("source")} className={selectClass}>
          <option value="">All sources</option>
          <option value="mobile">Mobile app</option>
          <option value="admin">Admin dashboard</option>
          <option value="api">API</option>
          <option value="system">System</option>
        </select>
      )}
      {show("date_from") && (
        <label className="flex flex-col text-xs text-gray-500">
          From
          <input type="datetime-local" value={value.date_from} onChange={set("date_from")} className={selectClass} />
        </label>
      )}
      {show("date_to") && (
        <label className="flex flex-col text-xs text-gray-500">
          To
          <input type="datetime-local" value={value.date_to} onChange={set("date_to")} className={selectClass} />
        </label>
      )}
      {show("sort") && (
        <select aria-label="Sort by" value={value.sort} onChange={set("sort")} className={selectClass}>
          <option value="occurred_at">Sort: time</option>
          <option value="action">Sort: action</option>
          <option value="user_id">Sort: user</option>
          <option value="user_role">Sort: role</option>
          <option value="resource_type">Sort: resource</option>
          <option value="status">Sort: status</option>
        </select>
      )}
      {show("order") && (
        <select aria-label="Order" value={value.order} onChange={set("order")} className={selectClass}>
          <option value="desc">Newest first</option>
          <option value="asc">Oldest first</option>
        </select>
      )}
    </div>
  );
}
