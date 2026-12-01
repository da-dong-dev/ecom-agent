/** Trace 查询接口（内部排障页用，默认关闭）。 */
import { request } from "./base";

export type TraceStatus = "ok" | "slow" | "error";

export type TraceSummary = {
  trace_id: string;
  started_at: string;
  duration_ms: number;
  span_count: number;
  route: string | null;
  status: TraceStatus;
};

export type TraceSpan = {
  span_id: string;
  parent_span_id: string | null;
  name: string;
  start_at: string;
  end_at: string | null;
  duration_ms: number | null;
  attrs: Record<string, unknown>;
};

export type TraceDetail = {
  trace_id: string;
  started_at: string;
  duration_ms: number;
  route: string | null;
  status: TraceStatus;
  spans: TraceSpan[];
};

export type RecentTraceQuery = {
  limit?: number;
  status?: TraceStatus;
  slowMs?: number;
};

export async function listRecentTraces(
  query: RecentTraceQuery = {},
): Promise<TraceSummary[]> {
  const params = new URLSearchParams();
  if (query.limit !== undefined) params.set("limit", String(query.limit));
  if (query.status) params.set("status", query.status);
  if (query.slowMs !== undefined) params.set("slow_ms", String(query.slowMs));
  const suffix = params.toString() ? `?${params.toString()}` : "";
  const response = await request(`/api/traces/recent${suffix}`);
  const payload = (await response.json()) as { items: TraceSummary[] };
  return payload.items;
}

export async function getTrace(traceId: string): Promise<TraceDetail> {
  const response = await request(`/api/traces/${encodeURIComponent(traceId)}`);
  return (await response.json()) as TraceDetail;
}
