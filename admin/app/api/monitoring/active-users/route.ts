import type { NextRequest } from "next/server";
import { getActiveUsers } from "@/services/monitoring/monitoring-service";

export function GET(request: NextRequest) {
  return getActiveUsers(request);
}
