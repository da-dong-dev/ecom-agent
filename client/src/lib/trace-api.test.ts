import { afterEach, describe, expect, it, vi } from "vitest";

import { getTrace, listRecentTraces } from "./trace-api";

afterEach(() => {
  vi.unstubAllGlobals();
});

function _jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("trace API", () => {
  it("lists recent traces with filters", async () => {
    const fetchMock = vi.fn(
      async (_input: RequestInfo | URL, _init?: RequestInit) =>
        _jsonResponse({ items: [] }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await listRecentTraces({ limit: 5, status: "error", slowMs: 1000 });

    expect(fetchMock.mock.calls[0][0]).toBe(
      "/api/traces/recent?limit=5&status=error&slow_ms=1000",
    );
  });

  it("lists without query when no filters", async () => {
    const fetchMock = vi.fn(
      async (_input: RequestInfo | URL, _init?: RequestInit) =>
        _jsonResponse({ items: [] }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await listRecentTraces();

    expect(fetchMock.mock.calls[0][0]).toBe("/api/traces/recent");
  });

  it("encodes trace id", async () => {
    const fetchMock = vi.fn(
      async (_input: RequestInfo | URL, _init?: RequestInit) =>
        _jsonResponse({ trace_id: "a/b", spans: [] }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const trace = await getTrace("a/b");

    expect(trace.trace_id).toBe("a/b");
    expect(fetchMock.mock.calls[0][0]).toBe("/api/traces/a%2Fb");
  });
});
