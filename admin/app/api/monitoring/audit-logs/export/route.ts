import type { NextRequest } from "next/server";
import { exportAuditCsv } from "@/services/monitoring/monitoring-service";

export function GET(request: NextRequest) {
  return exportAuditCsv(request);
}
