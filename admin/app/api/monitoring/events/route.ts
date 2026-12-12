import type { NextRequest } from "next/server";
import { getEventTypes } from "@/services/monitoring/monitoring-service";

export function GET(request: NextRequest) {
  return getEventTypes(request);
}
