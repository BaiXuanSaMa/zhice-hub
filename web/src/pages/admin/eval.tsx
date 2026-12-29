import { Activity, Clock3, Coins, Database, Target } from "lucide-react";
import { useMemo } from "react";

import { ChartCard } from "@/components/charts/chart-card";
import type { ChartOption } from "@/components/charts/chart-theme";
import { ErrorState } from "@/components/common/error-state";
import { LoadingBlock, LoadingTiles } from "@/components/common/loading-block";
import { MetricTile } from "@/components/common/metric-tile";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAdminAudit, useAdminRuns, useEvalSummary } from "@/hooks/queries";
import { formatCny, formatDateTime, formatLatency, formatNumber, formatRatio } from "@/lib/format";
import { INTENT_LABELS } from "@/lib/labels";
import type { EvalSummary } from "@/lib/types";

const RETRIEVAL_LABELS: Record<string, string> = {
  intent_accuracy: "意图准确率",
  item_accuracy: "条目准确率",
  credits_accuracy: "学分准确率",
  citation_accuracy: "引用准确率",
};
const ANSWER_LABELS: Record<string, string> = {
  correct: "答对",
  total: "总数",
};

function ratioBar(source: Record<string, number | null>, labels: Record<string, string>): ChartOption {
  const entries = Object.entries(source).filter(([key, value]) => key in labels && typeof value === "number") as Array<[string, number]>;
  return {
    tooltip: { trigger: "axis" },
    grid: { left: 8, right: 12, top: 24, bottom: 4, containLabel: true },
    xAxis: { type: "category", data: entries.map(([key]) => labels[key] ?? key), axisTick: { show: false }, axisLabel: { fontSize: 10, interval: 0, width: 80, overflow: "break" } },
    yAxis: { type: "value", max: 1, splitLine: { lineStyle: { color: "var(--chart-grid)" } }, axisLabel: { fontSize: 10, formatter: (value: number) => String(Math.round(value * 100)) + "%" } },
    series: [
      {
        type: "bar",
        barMaxWidth: 30,
        itemStyle: { borderRadius: [6, 6, 0, 0] },
        label: { show: true, position: "top", fontSize: 10, formatter: (params: { value?: number }) => formatRatio(params.value ?? 0, 1) },
        data: entries.map(([, value]) => value),
      },
    ],
  } as ChartOption;
}

function latencyBar(summary: EvalSummary): ChartOption {
  return {
    tooltip: { trigger: "axis" },
    xAxis: { type: "category", data: ["平均", "P95"], axisTick: { show: false }, axisLabel: { fontSize: 11 } },
    yAxis: { type: "value", splitLine: { lineStyle: { color: "var(--chart-grid)" } }, axisLabel: { fontSize: 10, formatter: "{value}ms" } },
    series: [
      {
        type: "bar",
        barMaxWidth: 36,
        itemStyle: { borderRadius: [6, 6, 0, 0] },
        label: { show: true, position: "top", fontSize: 10, formatter: "{c}ms" },
        data: [summary.latency.avg_ms ?? 0, summary.latency.p95_ms ?? 0],
      },
    ],
  } as ChartOption;
}

export function AdminEvalPage() {
  const summaryQuery = useEvalSummary();
  const runsQuery = useAdminRuns();
  const auditQuery = useAdminAudit();

  const charts = useMemo(() => {
    const summary = summaryQuery.data;
    if (!summary) return null;
    return {
      retrieval: ratioBar(summary.retrieval, RETRIEVAL_LABELS),
      answers: ratioBar(summary.answers, ANSWER_LABELS),
      latency: latencyBar(summary),
    };
  }, [summaryQuery.data]);

  if (summaryQuery.isLoading) {
    return (
      <div className="space-y-5">
        <LoadingBlock rows={3} />
        <LoadingTiles />
      </div>
    );
  }
  if (summaryQuery.isError || !summaryQuery.data) {
    return <ErrorState error={summaryQuery.error} onRetry={() => void summaryQuery.refetch()} />;
  }

  const summary = summaryQuery.data;
  const runs = runsQuery.data?.items ?? [];
  const audits = auditQuery.data?.items ?? [];
  const totalCost = runs.reduce((total, run) => total + run.cost, 0);
  const answerTotal = Number(summary.answers.total ?? 0);
  const answerCorrect = Number(summary.answers.correct ?? 0);
  const answerRate = answerTotal > 0 ? answerCorrect / answerTotal : null;

  return (
    <div>
      <PageHeader
        eyebrow="管理端 · 评测看板"
        title="检索 / 答案 / 延迟 / 成本"
        description="数据来自 eval/reports 与 agent_runs：检索准确率、答案正确率、延迟与成本；运行记录与审计日志分页展示真实数据。"
        badges={
          <>
            <Badge variant="info">生成于 {formatDateTime(summary.generated_at)}</Badge>
            <Badge variant="outline">GET /api/admin/eval/summary</Badge>
          </>
        }
      />

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <MetricTile
          label="意图准确率"
          value={summary.retrieval.intent_accuracy === null || summary.retrieval.intent_accuracy === undefined ? "—" : Number(summary.retrieval.intent_accuracy) * 100}
          digits={1}
          suffix={summary.retrieval.intent_accuracy === null || summary.retrieval.intent_accuracy === undefined ? "" : "%"}
          hint={"样本 " + Number(summary.retrieval.samples ?? 0) + " 条"}
          icon={<Database />}
          tone="brand"
        />
        <MetricTile
          label="引用准确率"
          value={summary.retrieval.citation_accuracy === null || summary.retrieval.citation_accuracy === undefined ? "—" : Number(summary.retrieval.citation_accuracy) * 100}
          digits={1}
          suffix={summary.retrieval.citation_accuracy === null || summary.retrieval.citation_accuracy === undefined ? "" : "%"}
          hint="引用命中检索结果"
          icon={<Target />}
          tone="teal"
        />
        <MetricTile label="平均 / P95 延迟" value={Number(summary.latency.avg_ms ?? 0)} suffix=" ms" hint={"P95 " + formatLatency(Number(summary.latency.p95_ms ?? 0)) + " · 样本 " + Number(summary.latency.count ?? 0)} icon={<Clock3 />} tone="amber" />
        <MetricTile label="运行成本合计" value={Number(summary.cost.total ?? 0)} digits={4} suffix=" 元" hint={"tokens " + formatNumber(Number(summary.cost.tokens ?? 0)) + " · LLM " + Number(summary.cost.used_llm ?? 0) + " 次"} icon={<Coins />} tone="neutral" />
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        {charts ? (
          <>
            <ChartCard title="检索指标" description="意图 / 条目 / 学分 / 引用准确率" option={charts.retrieval} height={240} ariaLabel="检索指标柱状图" />
            <ChartCard title="答案正确率" description={"答对 " + answerCorrect + " / 共 " + answerTotal + " 条评测"} option={charts.answers} height={240} ariaLabel="答案指标柱状图" />
            <ChartCard title="延迟" description="平均与 P95（毫秒）" option={charts.latency} height={240} ariaLabel="延迟柱状图" />
          </>
        ) : null}
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card className="p-5">
          <CardTitle className="flex items-center gap-1.5">
            <Activity className="size-4 text-teal" />
            工作量大金标
          </CardTitle>
          <dl className="mt-3 space-y-2 text-xs">
            <div className="flex items-center justify-between">
              <dt className="text-muted">计分表 / 分类</dt>
              <dd className="tabular text-ink">
                {String(summary.workload.tables ?? "—")} / {String(summary.workload.categories ?? "—")}
              </dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-muted">特殊规则</dt>
              <dd className="tabular text-ink">{String(summary.workload.special_rules ?? "—")}</dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-muted">规则版本</dt>
              <dd className="tabular text-ink">{String(summary.workload.version ?? "—")}</dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-muted">答案正确率</dt>
              <dd className="tabular text-ink">{answerRate === null ? "暂无评测数据" : formatRatio(answerRate, 1)}</dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-muted">演示运行成本</dt>
              <dd className="tabular text-ink">{formatCny(totalCost, 4)}</dd>
            </div>
          </dl>
          <div className="mt-3">
            <p className="mb-1 text-[10px] text-muted">答案正确率（{answerCorrect}/{answerTotal}）</p>
            <Progress value={answerCorrect} max={answerTotal || 1} tone="teal" />
          </div>
          <p className="mt-3 rounded-lg border border-line/70 bg-surface-2/40 px-2.5 py-2 text-[11px] leading-relaxed text-muted">
            门槛：eval_all.py --fail-under 0.85；报告目录 {summary.report_file ?? "eval/reports"}。
          </p>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader className="pb-1">
            <CardTitle>运行与审计</CardTitle>
            <p className="mt-1 text-xs text-muted">最近 {runs.length} 次运行（agent_runs，含匿名 user_id=null）；审计记录发布/回滚/越权等敏感动作。</p>
          </CardHeader>
          <CardContent>
            <Tabs defaultValue="runs">
              <TabsList>
                <TabsTrigger value="runs">运行记录</TabsTrigger>
                <TabsTrigger value="audit">审计日志</TabsTrigger>
              </TabsList>
              <TabsContent value="runs" className="mt-0">
                {runsQuery.isLoading ? (
                  <LoadingBlock rows={3} />
                ) : runs.length === 0 ? (
                  <p className="py-4 text-xs text-muted">暂无运行记录。发起一次问答后会出现。</p>
                ) : (
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>问题</TableHead>
                        <TableHead>意图</TableHead>
                        <TableHead>用户</TableHead>
                        <TableHead className="text-right">延迟</TableHead>
                        <TableHead className="text-right">成本</TableHead>
                        <TableHead>时间</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {runs.map((run) => (
                        <TableRow key={run.id}>
                          <TableCell className="max-w-56">
                            <p className="truncate text-xs text-ink-soft">{run.query}</p>
                            <p className="mt-0.5 font-mono text-[10px] text-muted">{run.request_id}</p>
                          </TableCell>
                          <TableCell>
                            <Badge variant="info" className="text-[10px]">
                              {INTENT_LABELS[run.intent ?? ""] ?? run.intent ?? "—"}
                            </Badge>
                          </TableCell>
                          <TableCell className="text-[10px] text-muted">
                            {run.user_id ? <span className="font-mono">{run.user_id}</span> : "匿名"}
                          </TableCell>
                          <TableCell className="text-right tabular text-xs">{formatLatency(run.latency_ms)}</TableCell>
                          <TableCell className="text-right tabular text-xs">{formatCny(run.cost, 4)}</TableCell>
                          <TableCell className="whitespace-nowrap text-[10px] text-muted">{formatDateTime(run.created_at)}</TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                )}
              </TabsContent>
              <TabsContent value="audit" className="mt-0">
                {auditQuery.isLoading ? (
                  <LoadingBlock rows={3} />
                ) : audits.length === 0 ? (
                  <p className="py-4 text-xs text-muted">暂无审计记录。</p>
                ) : (
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>动作</TableHead>
                        <TableHead>操作者</TableHead>
                        <TableHead>对象</TableHead>
                        <TableHead>IP</TableHead>
                        <TableHead>时间</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {audits.map((audit) => (
                        <TableRow key={audit.id}>
                          <TableCell className="font-mono text-[10px] text-ink-soft">{audit.action}</TableCell>
                          <TableCell className="text-[10px]">{audit.actor_id ?? "匿名"}</TableCell>
                          <TableCell className="font-mono text-[10px] text-muted">{audit.target ?? "—"}</TableCell>
                          <TableCell className="font-mono text-[10px] text-muted">{audit.ip ?? "—"}</TableCell>
                          <TableCell className="whitespace-nowrap text-[10px] text-muted">{formatDateTime(audit.created_at)}</TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                )}
              </TabsContent>
            </Tabs>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
