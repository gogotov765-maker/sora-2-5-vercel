// GET /api/jobs/[id] — статус задачи генерации для поллинга с клиента.

import { NextResponse } from "next/server";
import { db } from "@/lib/db";
import { jobPublic } from "@/lib/job-runner";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(
  _req: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  const job = await db.job.findUnique({ where: { id } });
  if (!job) {
    return NextResponse.json({ error: "Задача не найдена" }, { status: 404 });
  }
  return NextResponse.json({ job: jobPublic(job) });
}
