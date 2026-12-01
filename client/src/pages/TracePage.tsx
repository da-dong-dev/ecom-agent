import {
  Alert,
  Button,
  Card,
  Empty,
  Input,
  List,
  Segmented,
  Space,
  Spin,
  Tag,
  Timeline,
  Typography,
} from "antd";
import { ReloadOutlined, SearchOutlined } from "@ant-design/icons";
import { useCallback, useEffect, useState } from "react";

import {
  getTrace,
  listRecentTraces,
  type TraceDetail,
  type TraceSpan,
  type TraceStatus,
  type TraceSummary,
} from "../lib/trace-api";

const STATUS_COLOR: Record<TraceStatus, string> = {
  ok: "green",
  slow: "gold",
  error: "red",
};

const STATUS_LABEL: Record<TraceStatus, string> = {
  ok: "正常",
  slow: "慢",
  error: "异常",
};

const STATUS_OPTIONS = [
  { label: "全部", value: "all" },
  { label: "异常", value: "error" },
  { label: "慢请求", value: "slow" },
] as const;

type StatusFilter = (typeof STATUS_OPTIONS)[number]["value"];

/** `#/traces?trace_id=xxx` —— 没引路由，和 ReviewPage 一样用 hash 分流。 */
function readHashTraceId(): string {
  const hash = window.location.hash.replace(/^#\/?/, "");
  const [path, query = ""] = hash.split("?");
  if (path !== "traces") return "";
  return new URLSearchParams(query).get("trace_id") ?? "";
}

function writeHashTraceId(traceId: string) {
  const next = traceId
    ? `#/traces?trace_id=${encodeURIComponent(traceId)}`
    : "#/traces";
  if (window.location.hash !== next) {
    window.history.replaceState(null, "", next);
  }
}

function durationText(ms: number | null): string {
  if (ms === null) return "未结束";
  return `${ms} ms`;
}

function SpanItem({ span }: { span: TraceSpan }) {
  const failed = span.end_at === null;
  return (
    <Timeline.Item color={failed ? "red" : "blue"}>
      <Space direction="vertical" size={2} style={{ width: "100%" }}>
        <Space wrap>
          <Typography.Text strong>{span.name}</Typography.Text>
          {span.duration_ms !== null && span.duration_ms >= 1000 ? (
            <Tag color="gold">{durationText(span.duration_ms)}</Tag>
          ) : (
            <Typography.Text type="secondary">
              {durationText(span.duration_ms)}
            </Typography.Text>
          )}
        </Space>
        <pre
          style={{
            margin: 0,
            fontSize: 12,
            background: "#f6f8fa",
            padding: "6px 8px",
            borderRadius: 6,
            whiteSpace: "pre-wrap",
            wordBreak: "break-all",
          }}
        >
          {JSON.stringify(span.attrs, null, 2)}
        </pre>
      </Space>
    </Timeline.Item>
  );
}

export function TracePage() {
  const [traceId, setTraceId] = useState(readHashTraceId);
  const [detail, setDetail] = useState<TraceDetail | null>(null);
  const [recent, setRecent] = useState<TraceSummary[]>([]);
  const [filter, setFilter] = useState<StatusFilter>("all");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async (id: string) => {
    if (!id) return;
    setLoading(true);
    setError("");
    try {
      const trace = await getTrace(id);
      setDetail(trace);
      setTraceId(id);
      writeHashTraceId(id);
    } catch {
      setDetail(null);
      setError("查不到这条 trace，确认接口开关和 id");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadRecent = useCallback(async (next: StatusFilter) => {
    try {
      const items = await listRecentTraces({
        limit: 20,
        status: next === "all" ? undefined : next,
      });
      setRecent(items);
    } catch {
      setRecent([]);
    }
  }, []);

  useEffect(() => {
    void loadRecent("all");
    const initial = readHashTraceId();
    if (initial) {
      void load(initial);
    }
  }, [load, loadRecent]);

  return (
    <main className="app-shell">
      <header className="app-header">
        <div className="brand">
          <div className="brand-logo">追</div>
          <div>
            <Typography.Title level={3} className="brand-title">
              Trace 排障
            </Typography.Title>
            <Typography.Text className="brand-subtitle">
              按 trace_id 看一次请求经过了哪些节点、各花了多久
            </Typography.Text>
          </div>
        </div>
      </header>

      <div className="workspace">
        <aside className="conversation-panel" style={{ padding: 12 }}>
          <Space direction="vertical" size={12} style={{ width: "100%" }}>
            <Segmented
              block
              options={[...STATUS_OPTIONS]}
              value={filter}
              onChange={(value) => {
                const next = value as StatusFilter;
                setFilter(next);
                void loadRecent(next);
              }}
            />
            <Space.Compact style={{ width: "100%" }}>
              <Input
                placeholder="粘贴 trace_id"
                value={traceId}
                onChange={(event) => setTraceId(event.target.value)}
                onPressEnter={() => void load(traceId)}
              />
              <Button
                icon={<SearchOutlined />}
                onClick={() => void load(traceId)}
              />
            </Space.Compact>
            <Space>
              <Typography.Text type="secondary">最近请求</Typography.Text>
              <Button
                size="small"
                icon={<ReloadOutlined />}
                onClick={() => void loadRecent(filter)}
              />
            </Space>
            <List
              size="small"
              dataSource={recent}
              locale={{ emptyText: "没有记录" }}
              renderItem={(item) => (
                <List.Item
                  style={{ cursor: "pointer", paddingInline: 0 }}
                  onClick={() => void load(item.trace_id)}
                >
                  <Space direction="vertical" size={0}>
                    <Space size={6}>
                      <Tag color={STATUS_COLOR[item.status]}>
                        {STATUS_LABEL[item.status]}
                      </Tag>
                      <Typography.Text>{item.route ?? "-"}</Typography.Text>
                    </Space>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      {item.trace_id.slice(0, 8)} · {item.duration_ms} ms ·{" "}
                      {item.span_count} spans
                    </Typography.Text>
                  </Space>
                </List.Item>
              )}
            />
          </Space>
        </aside>

        <section className="chat-column">
          <Card
            title={detail ? `trace ${detail.trace_id.slice(0, 12)}` : "调用链"}
            extra={
              detail ? (
                <Space>
                  <Tag color={STATUS_COLOR[detail.status]}>
                    {STATUS_LABEL[detail.status]}
                  </Tag>
                  <Typography.Text type="secondary">
                    {detail.duration_ms} ms · {detail.spans.length} spans
                  </Typography.Text>
                </Space>
              ) : null
            }
          >
            {error ? <Alert type="error" showIcon message={error} /> : null}
            {loading ? <Spin /> : null}
            {!loading && !detail && !error ? (
              <Empty description="左侧选一条，或粘贴 trace_id" />
            ) : null}
            {detail ? (
              <Timeline>
                {detail.spans.map((span) => (
                  <SpanItem key={span.span_id} span={span} />
                ))}
              </Timeline>
            ) : null}
          </Card>
        </section>
      </div>
    </main>
  );
}
