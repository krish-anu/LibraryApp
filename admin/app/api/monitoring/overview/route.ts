import type { NextRequest } from "next/server";
import { getOverview } from "@/services/monitoring/monitoring-service";

export function GET(request: NextRequest) {
  return getOverview(request);
}
