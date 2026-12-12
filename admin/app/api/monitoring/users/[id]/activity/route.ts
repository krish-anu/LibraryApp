import type { NextRequest } from "next/server";
import { getUserActivity } from "@/services/monitoring/monitoring-service";

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params;
  return getUserActivity(request, id);
}
