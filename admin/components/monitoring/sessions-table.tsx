"use client";

import { Monitor, Smartphone } from "lucide-react";
import { formatUtcDateTime } from "@/lib/utils";
import {
  PresenceBadge,
  RoleBadge,
  type SessionEntry,
  formatDuration,
  timeAgo,
} from "./shared";

function DeviceCell({ session }: { session: SessionEntry }) {
  const Icon = session.platform === "web" ? Monitor : Smartphone;
  return (
    <div className="flex items-center gap-2">
      <Icon className="h-4 w-4 text-gray-400" aria-hidden="true" />
      <div>
        <p className="text-sm capitalize text-gray-900">
          {session.platform} · {session.app_source}
        </p>
        <p className="text-xs text-gray-500">
          {[session.device_name || session.device_model, session.os_version, session.app_version && `v${session.app_version}`]
            .filter(Boolean)
            .join(" · ") || "Unknown device"}
        </p>
      </div>
    </div>
  );
}

export function SessionsTable({
  sessions,
  showEnded = false,
  showUser = true,
}: {
  sessions: SessionEntry[];
  showEnded?: boolean;
  showUser?: boolean;
}) {
  const th = "px-4 py-3 text-left text-xs font-medium uppercase tracking-wider text-gray-500";
  return (
    <>
      <div className="divide-y divide-gray-200 md:hidden">
        {sessions.map((session) => (
          <div key={session.id} className="space-y-2 p-4">
            <div className="flex items-center justify-between">
              <p className="font-medium text-gray-900">{session.user_name || session.user_id}</p>
              <PresenceBadge presence={session.presence} />
            </div>
            <DeviceCell session={session} />
            <p className="text-xs text-gray-500">
              Signed in {formatUtcDateTime(session.started_at)} · last active {timeAgo(session.last_seen_at)} ·{" "}
              {formatDuration(session.duration_seconds)}
            </p>
          </div>
        ))}
      </div>
      <div className="hidden overflow-x-auto md:block">
        <table className="w-full">
          <thead className="border-b border-gray-200 bg-gray-50">
            <tr>
              {showUser && <th className={th}>User</th>}
              {showUser && <th className={th}>Role</th>}
              <th className={th}>Status</th>
              <th className={th}>Device &amp; platform</th>
              <th className={th}>Login time</th>
              <th className={th}>Last active</th>
              <th className={th}>Duration</th>
              {showEnded && <th className={th}>Ended</th>}
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200 bg-white">
            {sessions.map((session) => (
              <tr key={session.id} className="hover:bg-gray-50">
                {showUser && (
                  <td className="px-4 py-3 text-sm">
                    <p className="font-medium text-gray-900">{session.user_name || "Unknown user"}</p>
                    <p className="max-w-[14rem] truncate text-xs text-gray-500">
                      {session.user_email || session.user_id}
                    </p>
                  </td>
                )}
                {showUser && (
                  <td className="px-4 py-3">
                    <RoleBadge role={session.user_role} />
                  </td>
                )}
                <td className="px-4 py-3">
                  <PresenceBadge presence={session.presence} />
                </td>
                <td className="px-4 py-3">
                  <DeviceCell session={session} />
                </td>
                <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600">
                  {formatUtcDateTime(session.started_at)}
                </td>
                <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600" title={session.last_seen_at}>
                  {timeAgo(session.last_seen_at)}
                </td>
                <td className="px-4 py-3 text-sm text-gray-600">{formatDuration(session.duration_seconds)}</td>
                {showEnded && (
                  <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600">
                    {session.ended_at ? formatUtcDateTime(session.ended_at) : "-"}
                    {session.end_reason && (
                      <p className="text-xs text-gray-400">{session.end_reason.replace("_", " ")}</p>
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
