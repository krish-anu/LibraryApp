import type { NextRequest } from "next/server";
import { getMonitoringConfig } from "@/services/monitoring/monitoring-service";

export function GET(request: NextRequest) {
  return getMonitoringConfig(request);
}
