// GET /api/quota — текущее состояние квот сайта (40 в день, сброс в 00:00 МСК).

import { NextResponse } from "next/server";
import { getQuota } from "@/lib/quota";
import { recoverStaleJobs } from "@/lib/job-runner";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET() {
  await recoverStaleJobs();
  const quota = await getQuota();
  return NextResponse.json(quota);
}
