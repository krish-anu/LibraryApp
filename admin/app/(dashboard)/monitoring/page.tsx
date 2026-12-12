"use client";

import { useMemo } from "react";
import Link from "next/link";
import {
  Activity,
  AlertOctagon,
  BookOpen,
  CalendarCheck,
  LogIn,
  ShieldAlert,
  Smartphone,
  Users,
} from "lucide-react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { StatCard } from "@/components/ui/stat-card";
import { Badge } from "@/components/ui/badge";
import {
  AuditTable,
  type AuditEntry,
  EmptyState,
  ErrorBanner,
  LoadingState,
  Panel,
  RefreshInfo,
  timeAgo,
} from "@/components/monitoring/shared";
import { useMonitoringData } from "@/components/monitoring/use-monitoring-data";

interface Overview {
  online_users: number;
  away_users: number;
  active_sessions: number;
  signed_in_users: number;
  sessions_by_platform: Record<string, number>;
  today: {
    logins: number;
    failed_logins: number;
    business_activities: number;
    reservations: number;
    loans: number;
    returns: number;
    failures: number;
    access_denied: number;
    system_errors: number;
  };
  recent_admin_activity: AuditEntry[];
  recent_system_errors: {
    id: string;
    occurred_at: string;
    level: string;
    message: string;
    path: string | null;
    exception_type: string | null;
  }[];
  trend: { date: string; logins: number; loans: number; reservations: number; failures: number }[];
}

const SERIES = [
  { key: "logins", label: "Logins", color: "#1E3A5F" },
  { key: "loans", label: "Loans", color: "#2563EB" },
  { key: "reservations", label: "Reservations", color: "#059669" },
  { key: "failures", label: "Failures", color: "#DC2626" },
] as const;

export default function MonitoringOverviewPage() {
  // Timezone offset makes "today" mean the administrator's local day.
  const url = useMemo(
    () => `/api/monitoring/overview?tz_offset_minutes=${new Date().getTimezoneOffset()}`,
    [],
  );
  const { data, loading, error, lastUpdated, reload } = useMonitoringData<Overview>(url, {
    refreshMs: 30_000,
  });

  if (loading && !data) return <LoadingState />;

  const trend = (data?.trend ?? []).map((point) => ({
    ...point,
    label: new Date(`${point.date}T00:00:00`).toLocaleDateString(undefined, {
      month: "short",
      day: "numeric",
    }),
  }));

  return (
    <div className="space-y-6">
      <ErrorBanner message={error} onRetry={reload} />
      <div className="flex justify-end">
        <RefreshInfo lastUpdated={lastUpdated} onRefresh={reload} loading={loading} />
      </div>
      {data && (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatCard
              title="Online now"
              value={data.online_users}
              change={`${data.away_users} away · ${data.signed_in_users} signed in`}
              icon={Users}
              iconColor="bg-green-100 text-green-600"
            />
            <StatCard
              title="Active sessions"
              value={data.active_sessions}
              change={
                Object.entries(data.sessions_by_platform)
                  .map(([platform, count]) => `${platform}: ${count}`)
                  .join(" · ") || "No active devices"
              }
              icon={Smartphone}
            />
            <StatCard
              title="Logins today"
              value={data.today.logins}
              change={`${data.today.failed_logins} failed (observed)`}
              changeType={data.today.failed_logins ? "negative" : "neutral"}
              icon={LogIn}
              iconColor="bg-indigo-100 text-indigo-600"
            />
            <StatCard
              title="Business activities today"
              value={data.today.business_activities}
              change={`${data.today.failures} failed operations`}
              changeType={data.today.failures ? "negative" : "neutral"}
              icon={Activity}
              iconColor="bg-purple-100 text-purple-600"
            />
            <StatCard
              title="Loans today"
              value={data.today.loans}
              change={`${data.today.returns} returns`}
              icon={BookOpen}
              iconColor="bg-blue-100 text-blue-600"
            />
            <StatCard
              title="Reservations today"
              value={data.today.reservations}
              icon={CalendarCheck}
              iconColor="bg-emerald-100 text-emerald-600"
            />
            <StatCard
              title="Access denied today"
              value={data.today.access_denied}
              icon={ShieldAlert}
              iconColor="bg-amber-100 text-amber-600"
            />
            <StatCard
              title="System errors today"
              value={data.today.system_errors}
              icon={AlertOctagon}
              iconColor="bg-red-100 text-red-600"
            />
          </div>

          <Panel title="Activity trend" description="Daily counts from the audit trail (last 14 days)">
            <div className="h-72 p-4">
              {trend.some((p) => p.logins || p.loans || p.reservations || p.failures) ? (
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={trend} margin={{ top: 12, right: 18, bottom: 8, left: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="label" tick={{ fontSize: 12 }} tickLine={false} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 12 }} tickLine={false} />
                    <Tooltip />
                    <Legend />
                    {SERIES.map((series) => (
                      <Line
                        key={series.key}
                        type="monotone"
                        dataKey={series.key}
                        name={series.label}
                        stroke={series.color}
                        strokeWidth={2}
                        dot={false}
                      />
                    ))}
                  </LineChart>
                </ResponsiveContainer>
              ) : (
                <div className="flex h-full items-center justify-center rounded-lg bg-gray-50 text-sm text-gray-500">
                  No activity recorded in this period
                </div>
              )}
            </div>
          </Panel>

          <div className="grid gap-6 xl:grid-cols-3">
            <div className="xl:col-span-2">
              <Panel
                title="Recent administrative activity"
                actions={
                  <Link href="/monitoring/activity?user_role=admin" className="text-sm font-medium text-[#1E3A5F]">
                    View all
                  </Link>
                }
              >
                {data.recent_admin_activity.length ? (
                  <AuditTable entries={data.recent_admin_activity} />
                ) : (
                  <EmptyState message="No administrative activity yet" />
                )}
              </Panel>
            </div>
            <Panel
              title="Recent system errors"
              actions={
                <Link href="/monitoring/system-logs" className="text-sm font-medium text-[#1E3A5F]">
                  View logs
                </Link>
              }
            >
              {data.recent_system_errors.length ? (
                <ul className="divide-y divide-gray-100">
                  {data.recent_system_errors.map((item) => (
                    <li key={item.id} className="space-y-1 p-4">
                      <div className="flex items-center justify-between gap-2">
                        <Badge variant="danger">{item.level}</Badge>
                        <span className="text-xs text-gray-400">{timeAgo(item.occurred_at)}</span>
                      </div>
                      <p className="text-sm text-gray-800">{item.message}</p>
                      <p className="text-xs text-gray-500">
                        {[item.exception_type, item.path].filter(Boolean).join(" · ")}
                      </p>
                    </li>
                  ))}
                </ul>
              ) : (
                <EmptyState message="No recent errors" />
              )}
            </Panel>
          </div>
        </>
      )}
    </div>
  );
}
