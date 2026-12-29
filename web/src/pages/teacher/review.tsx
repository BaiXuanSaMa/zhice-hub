import { Check, ClipboardCheck, Copy, FileText, Loader2, Play, Sparkles, Upload } from "lucide-react";
import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { MarkdownLite } from "@/components/common/markdown-lite";
import { VerdictPill } from "@/components/common/status-pill";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import * as api from "@/lib/api";
import { errorMessage, errorToastExtras } from "@/lib/errors";
import { formatDateTime, formatNumber, formatRatio, keyOf } from "@/lib/format";
import type { ReplyItem, ReviewBatch, SummarizeResponse } from "@/lib/types";
import { useToast } from "@/providers/toast-provider";
import { cn } from "@/lib/utils";

/**
 * 通过率的展示口径。
 *
 * 契约（后端 W2 同一批交付）：batch.pass_rate 是 **0~1 比例**（0.333 表示 33.3%），
 * 因此统一用 formatRatio（内部 ×100）。这里不加"值大于 1.5 就当成百分数"的兼容猜测：
 * 那种启发式会把契约缺陷藏起来，一旦后端回退也看不出来。
 * 取而代之的是 DEV 期显式告警——真出现口径不一致，开发时就能立刻发现。
 */
function passRateText(passRate: number | null | undefined): string {
  if (typeof passRate === "number" && import.meta.env.DEV && passRate > 1.5) {
    console.warn(
      "[review] pass_rate=" + passRate + " 超出 0~1 比例范围，后端可能仍在使用百分数口径（应与 W2 对齐）",
    );
  }
  return formatRatio(passRate, 1);
}

export function TeacherReviewPage() {
  const { toast } = useToast();
  const [batch, setBatch] = useState<ReviewBatch | null>(null);
  const [replies, setReplies] = useState<ReplyItem[]>([]);
  const [onlyFailed, setOnlyFailed] = useState(true);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [summary, setSummary] = useState<SummarizeResponse | null>(null);
  const [summaryTitle, setSummaryTitle] = useState("素拓材料批次综述");
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [files, setFiles] = useState<File[]>([]);

  const reviewMutation = useMutation({
    mutationFn: async () => {
      if (!__DEMO_ACCOUNTS_ENABLED__) throw new Error("当前构建未启用演示批次。");
      const { REVIEW_SAMPLE_ROWS, REVIEW_SAMPLE_HEADERS } = await import("@/lib/review-sample");
      return api.fetchTeacherReview(REVIEW_SAMPLE_ROWS, REVIEW_SAMPLE_HEADERS);
    },
    onSuccess: (response) => {
      setBatch(response.batch);
      setReplies([]);
      toast({
        title: "初审完成（服务端规则复算）",
        description: "共 " + response.batch.total + " 条：通过 " + (response.batch.counts.pass ?? 0) + " / 待核实 " + (response.batch.counts.warn ?? 0) + " / 退回 " + (response.batch.counts.reject ?? 0),
        variant: "success",
      });
    },
    onError: (mutationError: unknown) => {
      toast({ title: "初审失败", description: errorMessage(mutationError), variant: "error", ...errorToastExtras(mutationError) });
    },
  });

  const repliesMutation = useMutation({
    mutationFn: () => api.fetchTeacherReplies(batch as unknown as Record<string, unknown>, onlyFailed),
    onSuccess: (response) => {
      setReplies(response.items);
      toast({ title: "已生成 " + response.items.length + " 条回复话术", variant: "success" });
    },
    onError: (mutationError: unknown) => {
      toast({ title: "生成话术失败", description: errorMessage(mutationError), variant: "error", ...errorToastExtras(mutationError) });
    },
  });

  const summarizeMutation = useMutation({
    mutationFn: () => api.fetchTeacherSummarize(summaryTitle, files),
    onSuccess: (response) => {
      setSummary(response);
      toast({ title: "批次综述已生成", variant: "success" });
    },
    onError: (mutationError: unknown) => {
      toast({ title: "生成综述失败", description: errorMessage(mutationError), variant: "error", ...errorToastExtras(mutationError) });
    },
  });

  const handleCopy = async (key: string, text: string) => {
    try {
      await navigator.clipboard?.writeText(text);
      setCopiedKey(key);
      toast({ title: "话术已复制", variant: "success" });
      window.setTimeout(() => setCopiedKey(null), 1600);
    } catch {
      toast({ title: "复制失败", description: "浏览器未授权剪贴板，可手动选中复制。", variant: "error" });
    }
  };

  return (
    <div>
      <PageHeader
        eyebrow="教师工作台 · 材料初审"
        title="素拓材料批量初审"
        description="提交申报行后由服务端规则引擎逐条复算（不接受手填分数），输出结论、条款依据与退回话术。"
        badges={
          <>
            <Badge variant="info">POST /api/teacher/review</Badge>
            {batch ? <Badge variant="outline">批次 {batch.total} 条 · {formatDateTime(batch.reviewed_at)}</Badge> : null}
            <Badge variant="warn">CR-06：仅本学院数据</Badge>
          </>
        }
      />

      {batch ? (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Card className="p-4">
              <p className="text-xs text-muted">本批申报</p>
              <p className="mt-1 font-serif text-2xl font-semibold tabular text-ink">{batch.total}</p>
              <p className="mt-1 text-[11px] text-muted">审核人 {batch.reviewer}</p>
            </Card>
            <Card className="p-4">
              <p className="text-xs text-muted">通过</p>
              <p className="mt-1 font-serif text-2xl font-semibold tabular text-ok">{batch.counts.pass ?? 0}</p>
              <p className="mt-1 text-[11px] text-muted">通过率 {passRateText(batch.pass_rate)}</p>
            </Card>
            <Card className="p-4">
              <p className="text-xs text-muted">待核实 / 退回</p>
              <p className="mt-1 font-serif text-2xl font-semibold tabular text-amber">
                {(batch.counts.warn ?? 0) + (batch.counts.reject ?? 0)}
              </p>
              <p className="mt-1 text-[11px] text-muted">待核实 {batch.counts.warn ?? 0} · 退回 {batch.counts.reject ?? 0}</p>
            </Card>
            <Card className="p-4">
              <p className="text-xs text-muted">申报 / 复算合计（学分）</p>
              <p className="mt-1 font-serif text-2xl font-semibold tabular text-ink">
                {formatNumber(batch.declared_sum)} / {formatNumber(batch.calc_sum)}
              </p>
              <p className="mt-1 text-[11px] text-muted">多报 {formatNumber(batch.diff_sum)} 学分</p>
            </Card>
          </div>

          <Card className="mt-4">
            <CardHeader className="flex-row items-center justify-between pb-2">
              <CardTitle>逐条校验结果</CardTitle>
              <Badge variant="outline">规则引擎复算 + 条款引用</Badge>
            </CardHeader>
            <CardContent className="px-0 pb-2 pt-1">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>学生</TableHead>
                    <TableHead>申报项目</TableHead>
                    <TableHead className="text-right">申报分</TableHead>
                    <TableHead className="text-right">复算分</TableHead>
                    <TableHead>结论</TableHead>
                    <TableHead>依据 / 问题</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {batch.results.map((row, index) => (
                    <TableRow key={row.student_id + "-" + index} className={cn(row.verdict === "reject" && "bg-danger-soft/25")}>
                      <TableCell>
                        <p className="text-xs font-medium text-ink">{row.name || "—"}</p>
                        <p className="font-mono text-[10px] text-muted">{row.student_id}</p>
                      </TableCell>
                      <TableCell>
                        <p className="text-xs text-ink-soft">{row.item_text || "—"}</p>
                        <p className="mt-0.5 text-[10px] text-muted">{row.module || "未归类"} · 匹配度 {formatNumber(row.match_score, 2)}</p>
                        {row.candidates.length > 0 ? (
                          <p className="mt-0.5 text-[10px] leading-relaxed text-amber">
                            候选：{row.candidates.slice(0, 3).map((candidate) => candidate.name).join(" / ")}
                          </p>
                        ) : null}
                      </TableCell>
                      <TableCell className="text-right tabular text-xs">{row.declared === null ? "—" : formatNumber(row.declared)}</TableCell>
                      <TableCell className="text-right tabular text-xs font-medium">{row.credits === null ? "—" : formatNumber(row.credits)}</TableCell>
                      <TableCell>
                        <VerdictPill verdict={row.verdict} />
                      </TableCell>
                      <TableCell className="max-w-80">
                        {row.reasons.length > 0 ? (
                          <ul className="space-y-0.5">
                            {row.reasons.map((reason, reasonIndex) => (
                              <li key={keyOf(reason, reasonIndex)} className="text-[11px] leading-relaxed text-amber">
                                · {reason}
                              </li>
                            ))}
                          </ul>
                        ) : (
                          <p className="text-[11px] text-ok">材料与分值一致</p>
                        )}
                        <p className="mt-1 text-[10px] text-muted">
                          {row.clause || "—"}
                          {row.proof ? " · 需材料：" + row.proof : ""}
                        </p>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>

          {batch.duplicates.length > 0 ? (
            <Card className="mt-4 border-amber/25 bg-amber-soft/40 p-4">
              <p className="text-xs font-medium text-ink">重复申报（{batch.duplicates.length}）</p>
              <pre className="mt-1 overflow-x-auto text-[10px] text-muted">{JSON.stringify(batch.duplicates, null, 2)}</pre>
            </Card>
          ) : null}

          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader className="flex-row items-center justify-between pb-2">
                <CardTitle>退回 / 待核实话术</CardTitle>
                <div className="flex items-center gap-2">
                  <label className="flex items-center gap-1 text-[11px] text-muted">
                    <input type="checkbox" checked={onlyFailed} onChange={(event) => setOnlyFailed(event.target.checked)} />
                    仅不合格
                  </label>
                  <Button variant="outline" size="sm" onClick={() => repliesMutation.mutate()} disabled={repliesMutation.isPending}>
                    {repliesMutation.isPending ? <Loader2 className="size-3 animate-spin" /> : <Sparkles className="size-3" />}
                    生成话术
                  </Button>
                </div>
              </CardHeader>
              <CardContent className="space-y-2">
                {replies.length === 0 ? (
                  <p className="text-xs leading-relaxed text-muted">点击「生成话术」按复核结果生成可直接发给学生的说明（POST /api/teacher/replies）。</p>
                ) : (
                  replies.map((item) => (
                    <div key={item.student_id + item.item} className="rounded-lg border border-line/70 bg-surface-2/40 p-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <p className="text-xs font-medium text-ink">
                          {item.name} · {item.item}
                          <Badge variant="outline" className="ml-1.5 scale-90">{item.verdict}</Badge>
                        </p>
                        <Button variant="ghost" size="icon-sm" onClick={() => void handleCopy(item.student_id + item.item, item.text)} aria-label="复制话术">
                          {copiedKey === item.student_id + item.item ? <Check className="size-3.5 text-ok" /> : <Copy className="size-3.5" />}
                        </Button>
                      </div>
                      <pre className="mt-1 whitespace-pre-wrap font-sans text-[11px] leading-relaxed text-muted">{item.text}</pre>
                    </div>
                  ))
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <CardTitle>材料综述（multipart 真实上传）</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Input value={summaryTitle} onChange={(event) => setSummaryTitle(event.target.value)} className="h-9 flex-1" aria-label="综述标题" />
                  <input
                    ref={fileInputRef}
                    type="file"
                    multiple
                    accept=".pdf,.docx,.md,.txt,.pptx,.xlsx"
                    className="hidden"
                    onChange={(event) => setFiles(Array.from(event.target.files ?? []))}
                  />
                  <Button variant="outline" size="sm" onClick={() => fileInputRef.current?.click()}>
                    <Upload className="size-3.5" />
                    {files.length > 0 ? files.length + " 个文件" : "选择文件"}
                  </Button>
                  <Button variant="primary" size="sm" onClick={() => summarizeMutation.mutate()} disabled={summarizeMutation.isPending}>
                    {summarizeMutation.isPending ? <Loader2 className="size-3 animate-spin" /> : <FileText className="size-3" />}
                    生成综述
                  </Button>
                </div>
                {files.length > 0 ? (
                  <p className="text-[10px] text-muted">已选：{files.map((file) => file.name).join("、")}</p>
                ) : (
                  <p className="text-[10px] text-muted">未选文件时走 JSON 分支（body 仅 title），返回"无可解析材料"提示。</p>
                )}
                {summary ? (
                  <div className="max-h-72 overflow-y-auto rounded-lg border border-line/70 bg-surface-2/30 p-3">
                    <MarkdownLite text={summary.text} />
                    {summary.outline.length > 0 ? (
                      <div className="mt-2 flex flex-wrap gap-1">
                        {summary.outline.map((item) => (
                          <Badge key={item} variant="neutral" className="text-[10px]">
                            {item}
                          </Badge>
                        ))}
                      </div>
                    ) : null}
                    <p className="mt-2 text-[10px] text-muted">
                      used_llm: {String(summary.used_llm)}
                      {summary.error ? " · error: " + summary.error : ""}
                    </p>
                  </div>
                ) : (
                  <p className="text-xs leading-relaxed text-muted">支持 PDF / DOCX / MD / 文本材料（≤20MB），服务端解析后生成综述。</p>
                )}
              </CardContent>
            </Card>
          </div>
        </>
      ) : (
        <Card className="mt-2 p-6">
          <div className="flex flex-col items-center gap-3 py-6 text-center">
            <span className="flex size-12 items-center justify-center rounded-2xl bg-teal-soft text-teal">
              <ClipboardCheck className="size-6" />
            </span>
            <div>
              <p className="font-serif text-sm font-semibold text-ink">尚未运行初审</p>
              <p className="mt-1 text-xs text-muted">
                {__DEMO_ACCOUNTS_ENABLED__ ? "运行合成申报批次，查看通过、补证和退回结果。" : "请在成果登记工作台处理实际审核事项。"}
              </p>
            </div>
            {__DEMO_ACCOUNTS_ENABLED__ ? (
              <Button variant="teal" onClick={() => reviewMutation.mutate()} disabled={reviewMutation.isPending}>
                {reviewMutation.isPending ? <Loader2 className="size-4 animate-spin" /> : <Play className="size-4" />}
                运行演示批次
              </Button>
            ) : null}
          </div>
        </Card>
      )}
    </div>
  );
}
