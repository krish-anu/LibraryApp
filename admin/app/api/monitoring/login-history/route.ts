import type { NextRequest } from "next/server";
import { getLoginHistory } from "@/services/monitoring/monitoring-service";

export function GET(request: NextRequest) {
  return getLoginHistory(request);
}
