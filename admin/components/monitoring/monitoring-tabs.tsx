"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";

const TABS = [
  { name: "Overview", href: "/monitoring" },
  { name: "Activity Logs", href: "/monitoring/activity" },
  { name: "Active Users", href: "/monitoring/active-users" },
  { name: "Login History", href: "/monitoring/login-history" },
  { name: "User Activity", href: "/monitoring/user-activity" },
  { name: "System Logs", href: "/monitoring/system-logs" },
];

export function MonitoringTabs() {
  const pathname = usePathname();
  return (
    <nav aria-label="Monitoring sections" className="border-b border-gray-200 bg-white px-4 sm:px-6 lg:px-8">
      <div className="-mb-px flex gap-1 overflow-x-auto">
        {TABS.map((tab) => {
          const active = pathname === tab.href;
          return (
            <Link
              key={tab.href}
              href={tab.href}
              aria-current={active ? "page" : undefined}
              className={cn(
                "whitespace-nowrap border-b-2 px-4 py-3 text-sm font-medium transition-colors",
                active
                  ? "border-[#1E3A5F] text-[#1E3A5F]"
                  : "border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700",
              )}
            >
              {tab.name}
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
