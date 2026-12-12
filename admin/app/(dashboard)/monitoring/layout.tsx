import { Header } from "@/components/layout/header";
import { MonitoringTabs } from "@/components/monitoring/monitoring-tabs";

export default function MonitoringLayout({ children }: { children: React.ReactNode }) {
  return (
    <div>
      <Header
        title="Monitoring & Audit"
        subtitle="Who is signed in, what they did, and what happened in the system"
      />
      <MonitoringTabs />
      <div className="px-4 py-6 sm:px-6 lg:px-8">{children}</div>
    </div>
  );
}
