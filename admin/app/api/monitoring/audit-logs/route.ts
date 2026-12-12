import type { NextRequest } from "next/server";
import { getAuditLogs } from "@/services/monitoring/monitoring-service";

export function GET(request: NextRequest) {
  return getAuditLogs(request);
}
