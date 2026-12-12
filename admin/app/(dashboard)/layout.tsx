import { Sidebar } from "@/components/layout/sidebar";
import { SessionHeartbeat } from "@/components/monitoring/session-heartbeat";

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <div className="min-h-screen bg-gray-50">
      <Sidebar />
      <SessionHeartbeat />
      <main className="min-h-screen lg:pl-64">{children}</main>
    </div>
  );
}
