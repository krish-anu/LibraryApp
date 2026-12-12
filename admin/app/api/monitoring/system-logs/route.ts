import type { NextRequest } from "next/server";
import { getSystemLogs } from "@/services/monitoring/monitoring-service";

export function GET(request: NextRequest) {
  return getSystemLogs(request);
}
