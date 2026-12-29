import { Link } from "react-router-dom";
import { Download, Info, ListChecks, ShieldCheck, Users } from "lucide-react";
import { useMemo, useState } from "react";

import { ChartCard } from "@/components/charts/chart-card";
import type { ChartOption } from "@/components/charts/chart-theme";
import { ErrorState } from "@/components/common/error-state";
import { LoadingBlock, LoadingTiles } from "@/components/common/loading-block";
import { MetricTile } from "@/components/common/metric-tile";
import { ExcludedPill } from "@/components/common/status-pill";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useTeacherWorkload, useWorkloadRules } from "@/hooks/queries";
import * as api from "@/lib/api";
import { errorMessage, errorToastExtras } from "@/lib/errors";
import { formatNumber, formatRatio, keyOf } from "@/lib/format";
import { COMPETITION_TYPE_LABELS, WORKLOAD_CATEGORY_LABELS } from "@/lib/labels";
import type { WorkloadCategory, WorkloadRow, WorkloadRules, WorkloadResponse } from "@/lib/types";
import { useAuth } from "@/providers/auth-provider";
import { useToast } from "@/providers/toast-provider";
import { cn } from "@/lib/utils";

/**
 * 年份选项：从制度实施年份 2024 至今。
 * 原来写死 [2024, 2025] 且默认 2024，跨年后教师看到的是过期年度。
 */
function recentYears(now = new Date()): number[] {
  const current = now.getFullYear();
  return Array.from({ length: Math.max(1, current - 2023) }, (_, i) => current - i);
}
const CATEGORY_TABS: { value: "all" | WorkloadCategory; label: string }[] = [
  { value: "all", label: "全部" },
  { value: "high_breakthrough", label: "高质量突破性" },
  { value: "high_excellent", label: "高质量优秀" },
  { value: "general", label: "一般性" },
];

function categoryBar(data: WorkloadResponse): ChartOption {
  const categories: WorkloadCategory[] = ["high_breakthrough", "high_excellent", "general"];
  return {
    tooltip: { trigger: "axis" },
    grid: { left: 8, right: 16, top: 20, bottom: 4, containLabel: true },
    xAxis: { type: "category", data: categories.map((category) => WORKLOAD_CATEGORY_LABELS[category]), axisTick: { show: false }, axisLabel: { fontSize: 10, interval: 0, width: 80, overflow: "break" } },
    yAxis: { type: "value", splitLine: { lineStyle: { color: "var(--chart-grid)" } }, axisLabel: { fontSize: 10 } },
    series: [
      {
        name: "计入分值",
        type: "bar",
        barMaxWidth: 40,
        itemStyle: { borderRadius: [8, 8, 0, 0] },
        label: { show: true, position: "top", fontSize: 10, formatter: "{c}" },
        data: categories.map((category) => data.rows
            .filter((row) => row.category === category && row.eligible)
            .reduce((total, row) => total + (row.points ?? 0), 0)),
      },
    ],
  } as ChartOption;
}

function excludedPie(data: WorkloadResponse): ChartOption {
  const counted = data.rows.filter((row) => row.eligible).length;
  return {
    tooltip: { trigger: "item" },
    legend: { bottom: 0, itemWidth: 8, itemHeight: 8, textStyle: { fontSize: 11 } },
    series: [
      {
        type: "pie",
        radius: ["48%", "70%"],
        center: ["50%", "44%"],
        label: { show: false },
        itemStyle: { borderWidth: 2, borderColor: "var(--token-surface)" },
        data: [
          { name: "计入合计", value: counted },
          { name: "剔除（保留明细）", value: data.rows.length - counted },
        ],
      },
    ],
  } as ChartOption;
}

function ruleLines(rules: WorkloadRules | undefined, data: WorkloadResponse): string[] {
  const lines: string[] = [];
  if (rules?.meta) lines.push("规则版本 " + rules.meta.version + " · " + rules.meta.doc_no);
  lines.push("分配比例合计须为 1，第一指导教师至少 " + formatRatio(data.limits.first_advisor_min_share, 0));
  lines.push("同一年度同一竞赛类型第一指导教师最多计 " + data.limits.first_advisor_max_projects_per_type + " 项");
  lines.push("同一作品同年同类竞赛只计最高级别奖励");
  if (data.limits.point_value_cny) lines.push("折算参考 " + data.limits.point_value_cny + " 元/分（只算分值，不算钱）");
  if (data.limits.high_quality_cap_note) lines.push(String(data.limits.high_quality_cap_note));
  return lines;
}

export function TeacherWorkloadPage() {
  const { user } = useAuth();
  const { toast } = useToast();
  const isAdmin = user?.role === "admin";
  // R-D2 P2：管理员默认演示工号只在 DEV/mock 预填，生产构建不内置演示账号
  const defaultAdminTeacherId = __USE_MOCK__ || import.meta.env.DEV ? "T9900001" : "";
  const years = useMemo(() => recentYears(), []);
  // 默认当年（useState 惰性初始化，避免每次渲染重建）
  const [year, setYear] = useState(() => new Date().getFullYear());
  const [category, setCategory] = useState<"all" | WorkloadCategory>("all");
  const [adminTeacherId, setAdminTeacherId] = useState(defaultAdminTeacherId);
  const [pendingTeacherId, setPendingTeacherId] = useState(defaultAdminTeacherId);

  const query = useMemo(
    () => ({
      year,
      category: category === "all" ? undefined : category,
      teacher_id: isAdmin ? adminTeacherId.trim() || undefined : undefined,
    }),
    [year, category, isAdmin, adminTeacherId],
  );
  const queryEnabled = !isAdmin || adminTeacherId.trim().length > 0;
  const workloadQuery = useTeacherWorkload(query, queryEnabled);
  const rulesQuery = useWorkloadRules();
  const data = workloadQuery.data;
  const charts = useMemo(() => (data ? { bar: categoryBar(data), pie: excludedPie(data) } : null), [data]);

  const handleExport = async () => {
    try {
      const filename = await api.downloadWorkloadCsv(query);
      toast({ title: "CSV 已导出", description: filename, variant: "success" });
    } catch (exportError) {
      toast({ title: "导出失败", description: errorMessage(exportError), variant: "error", ...errorToastExtras(exportError) });
    }
  };

  // 管理员还没填工号时查询是禁用的：这不是错误，不能走 ErrorState（原来会显示
  // "数据加载失败 · 未知错误"，因为 enabled=false 时 error 为空）。
  if (!queryEnabled) {
    return (
      <div className="space-y-5">
        <PageHeader
          eyebrow="教师工作台 · 指导工作量"
          title="指导工作量核算"
          description="管理员可查询任意教师；请输入教师工号后查看该年度的逐项核算明细。"
          badges={<Badge variant="brand">管理员：全校可查</Badge>}
        />
        <Link to="/teacher/workload/summary" className="underline">学院及校级工作量汇总</Link>
        <EmptyState
          icon={<Users className="size-5" />}
          title="请输入教师工号后查询"
          description="在下方输入框填入工号，即可查看该教师该年度的工作量明细与剔除项。"
        />
        <Card className="flex flex-wrap items-center gap-2 p-3">
          <Users className="size-4 text-muted" />
          <span className="text-xs text-muted">管理员查询教师工号</span>
          <Input
            value={pendingTeacherId}
            onChange={(event) => setPendingTeacherId(event.target.value)}
            className="h-8 w-40 font-mono text-xs"
            aria-label="教师工号"
          />
          <Button
            variant="outline"
            size="sm"
            onClick={() => setAdminTeacherId(pendingTeacherId)}
            disabled={!pendingTeacherId.trim()}
          >
            查询
          </Button>
        </Card>
      </div>
    );
  }

  if (workloadQuery.isLoading) {
    return (
      <div className="space-y-5">
        <LoadingBlock rows={3} />
        <LoadingTiles />
      </div>
    );
  }
  // 只有真正的错误才走 ErrorState（数据为空是另一种情况）
  if (workloadQuery.isError) {
    return <ErrorState error={workloadQuery.error} onRetry={() => void workloadQuery.refetch()} />;
  }
  if (!data) {
    return (
      <EmptyState
        icon={<ListChecks className="size-5" />}
        title="暂未查到该教师的工作量数据"
        description="该年度可能尚未录入指导项目，或工号不存在；请核对工号与年度后重试。"
        action={
          <Button variant="outline" size="sm" onClick={() => void workloadQuery.refetch()}>
            重新查询
          </Button>
        }
      />
    );
  }

  const counted = data.rows.filter((row) => row.eligible).length;
  const excluded = data.rows.length - counted;

  return (
    <div>
      <PageHeader
        eyebrow={`教师工作台 · 指导教师 ${data.teacher_id}`}
        title="指导工作量核算"
        description="按服务端规则逐项复算：基础分 × 分配比例；同作品只计最高、同类第一指导教师最多 4 项；剔除项保留明细供核对。"
        badges={
          <>
            <Badge variant="info">{data.year} 年度</Badge>
            {rulesQuery.data?.meta ? <Badge variant="outline">规则 {rulesQuery.data.meta.version} · {rulesQuery.data.meta.doc_no}</Badge> : null}
            <Badge variant={excluded > 0 ? "warn" : "ok"}>剔除 {excluded} 项</Badge>
            {isAdmin ? <Badge variant="brand">管理员：全校可查</Badge> : <Badge variant="neutral">数据范围：本人</Badge>}
          </>
        }
        actions={
          <>
            {(isAdmin || user?.scope === "学院") && <Link className="text-sm underline" to="/teacher/workload/summary">年度工作量汇总</Link>}
            {!isAdmin && <Link className="text-sm font-semibold underline" to="/teacher/claims">登记与审核成果</Link>}
            <Tabs value={String(year)} onValueChange={(value) => setYear(Number(value))}>
              <TabsList>
                {years.map((item) => (
                  <TabsTrigger key={item} value={String(item)}>
                    {item} 年
                  </TabsTrigger>
                ))}
              </TabsList>
            </Tabs>
            <Button variant="outline" size="sm" onClick={() => void handleExport()}>
              <Download className="size-3.5" />
              导出 CSV
            </Button>
          </>
        }
      />

      {isAdmin ? (
        <Card className="mb-4 flex flex-wrap items-center gap-2 p-3">
          <Users className="size-4 text-muted" />
          <span className="text-xs text-muted">管理员查询教师工号</span>
          <Input
            value={pendingTeacherId}
            onChange={(event) => setPendingTeacherId(event.target.value)}
            className="h-8 w-40 font-mono text-xs"
            aria-label="教师工号"
          />
          <Button variant="outline" size="sm" onClick={() => setAdminTeacherId(pendingTeacherId)} disabled={!pendingTeacherId.trim()}>
            查询
          </Button>
          <span className="text-[10px] text-muted">当前查询：{data.teacher_id}</span>
        </Card>
      ) : null}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <MetricTile label="计入合计" value={data.total} suffix=" 分" hint={counted + " 个项目计入"} icon={<ListChecks />} tone="brand" />
        <MetricTile label="高质量合计" value={data.high_quality_total} suffix=" 分" hint="突破性 + 优秀" icon={<ShieldCheck />} tone="teal" />
        <MetricTile label="一般性合计" value={data.general_total} suffix=" 分" hint="T9/T10 及特殊规则" tone="neutral" />
        <MetricTile label="剔除项" value={excluded} suffix=" 项" hint="重复 / 超上限 / 未获奖 / 表缺项" tone="amber" />
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        {charts ? (
          <>
            <ChartCard className="lg:col-span-2" title="分类别计入分值" description="仅统计 eligible=true 的行；剔除项在明细中标注原因。" option={charts.bar} height={250} ariaLabel="分类别计入分值柱状图" />
            <ChartCard title="计入 / 剔除" description="剔除项不参与合计，但保留供老师核对。" option={charts.pie} height={250} ariaLabel="计入与剔除占比环形图" />
          </>
        ) : null}
      </div>

      <Card className="mt-4">
        <CardHeader className="flex-col items-start gap-2 pb-2 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle>逐项明细</CardTitle>
            <p className="mt-1 text-xs text-muted">共 {data.rows.length} 条；分配比例合计须为 1，第一指导教师 ≥ 40%。</p>
          </div>
          <Tabs value={category} onValueChange={(value) => setCategory(value as "all" | WorkloadCategory)}>
            <TabsList>
              {CATEGORY_TABS.map((tab) => (
                <TabsTrigger key={tab.value} value={tab.value}>
                  {tab.label}
                </TabsTrigger>
              ))}
            </TabsList>
          </Tabs>
        </CardHeader>
        <CardContent className="px-0 pb-2 pt-1">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>项目</TableHead>
                <TableHead>级别 / 奖项</TableHead>
                <TableHead className="text-right">基础分</TableHead>
                <TableHead className="text-right">比例</TableHead>
                <TableHead className="text-right">计入分</TableHead>
                <TableHead>状态 / 条款</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.rows.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={6} className="py-8 text-center text-xs text-muted">
                    该年度暂无已审核的指导成果，请切换年份或核对工号。
                  </TableCell>
                </TableRow>
              ) : null}
              {data.rows.map((row: WorkloadRow) => (
                <TableRow key={String(row.project_id)} className={cn(!row.eligible && "bg-surface-2/30 text-muted")}>
                  <TableCell className="max-w-72">
                    <p className={cn("text-xs font-medium", row.eligible ? "text-ink" : "text-muted line-through decoration-line-strong/70")}>{row.title}</p>
                    <p className="mt-0.5 text-[10px] text-muted">
                      {WORKLOAD_CATEGORY_LABELS[row.category]} ·{" "}
                      {row.competition_type
                        ? COMPETITION_TYPE_LABELS[row.competition_type] ?? row.competition_type
                        : "类型待补"}
                      {row.special_type === "student_org" ? " · 学生组织 " + (row.service_years ?? 1) + " 年" : ""}
                      {row.special_type === "social_practice_team" ? " · " + (row.team_level ?? "") : ""}
                    </p>
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-xs">
                    {row.level ?? "—"}
                    <span className="text-muted"> / {row.award ?? "—"}</span>
                  </TableCell>
                  <TableCell className="text-right tabular">{formatNumber(row.base_points)}</TableCell>
                  <TableCell className="text-right tabular text-xs">{formatRatio(row.share, 0)}</TableCell>
                  <TableCell className="text-right tabular font-medium">{row.eligible ? formatNumber(row.points) : <span className="text-muted">0</span>}</TableCell>
                  <TableCell>
                    <div className="flex flex-col items-start gap-1">
                      <span className="flex flex-wrap items-center gap-1">
                        {row.eligible ? <Badge variant="ok">计入</Badge> : <ExcludedPill reason={row.excluded_reason} />}
                        {row.table_id ? <Badge variant="neutral" className="text-[10px]">{row.table_id}</Badge> : null}
                      </span>
                      <span className="text-[10px] leading-relaxed text-muted">{row.clause}</span>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <Card className="mt-4">
        <CardHeader className="pb-2">
          <CardTitle className="flex items-center gap-1.5">
            <Info className="size-4 text-teal" />
            规则口径与提示
          </CardTitle>
        </CardHeader>
        <CardContent>
          <ul className="space-y-1.5">
            {ruleLines(rulesQuery.data, data).map((line, lineIndex) => (
              <li key={keyOf(line, lineIndex)} className="flex items-start gap-2 text-xs leading-relaxed text-muted">
                <span className="mt-1.5 size-1.5 shrink-0 rounded-full bg-teal/60" />
                {line}
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
    </div>
  );
}