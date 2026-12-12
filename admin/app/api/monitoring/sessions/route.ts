import type { NextRequest } from "next/server";
import { getSessions } from "@/services/monitoring/monitoring-service";

export function GET(request: NextRequest) {
  return getSessions(request);
}
