import { BookOpenCheck, FileDiff, FileUp, Loader2, RotateCcw, Search, UploadCloud } from "lucide-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";

import { ErrorState } from "@/components/common/error-state";
import { LoadingBlock } from "@/components/common/loading-block";
import { PolicyStatusPill } from "@/components/common/status-pill";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { FieldHint, Input, Label } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePolicyDiff, usePolicyDocuments, usePolicySearch, usePolicyVersions } from "@/hooks/queries";
import * as api from "@/lib/api";
import { errorMessage, errorToastExtras } from "@/lib/errors";
import { formatDate, formatNumber } from "@/lib/format";
import { PACK_LABELS } from "@/lib/labels";
import type { PolicyUploadResponse } from "@/lib/types";
import { useToast } from "@/providers/toast-provider";
import { cn } from "@/lib/utils";

const PACK_OPTIONS = ["sutuo", "workload", "handbook", "dachuang"] as const;

export function AdminPolicyPage() {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const documentsQuery = usePolicyDocuments();
  const [documentId, setDocumentId] = useState<number | null>(null);
  const [versionId, setVersionId] = useState<number | null>(null);
  const versionsQuery = usePolicyVersions(documentId);
  const diffQuery = usePolicyDiff(versionId, Boolean(versionId));

  const [pack, setPack] = useState<string>("sutuo");
  const [title, setTitle] = useState("");
  const [docNo, setDocNo] = useState("示例〔2026〕99号");
  const [issuer, setIssuer] = useState("教务处");
  const [effectiveDate, setEffectiveDate] = useState("2026-09-01");
  const [file, setFile] = useState<File | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [versionFile, setVersionFile] = useState<File | null>(null);
  const versionFileRef = useRef<HTMLInputElement | null>(null);
  const [versionLabel, setVersionLabel] = useState("");

  const [keyword, setKeyword] = useState("素拓");
  const [submittedKeyword, setSubmittedKeyword] = useState("");
  const [searchVersion, setSearchVersion] = useState("published");
  const searchQuery = usePolicySearch(submittedKeyword, searchVersion);

  const documents = documentsQuery.data?.items ?? [];

  useEffect(() => {
    if (documentId === null && documents.length > 0) setDocumentId(documents[0]?.id ?? null);
  }, [documentId, documents]);

  useEffect(() => {
    const versions = versionsQuery.data?.items;
    if (!versions) return;
    if (!versions.some((version) => version.id === versionId)) {
      const preferred = versions.find((version) => version.status === "published") ?? versions[0];
      setVersionId(preferred?.id ?? null);
    }
  }, [versionId, versionsQuery.data]);

  const selectedDocument = useMemo(() => documents.find((document) => document.id === documentId) ?? null, [documentId, documents]);
  const selectedVersion = useMemo(
    () => versionsQuery.data?.items.find((version) => version.id === versionId) ?? null,
    [versionId, versionsQuery.data],
  );

  const refreshPolicy = async (result?: PolicyUploadResponse) => {
    await queryClient.invalidateQueries({ queryKey: ["policy"] });
    if (result) {
      setDocumentId(result.document_id);
      setVersionId(result.version_id);
    }
  };

  const uploadMutation = useMutation({
    mutationFn: () => {
      if (!file) throw new Error("请选择政策文件（.pdf / .docx / .md）");
      return api.uploadPolicyDocument({
        file,
        pack,
        title: title.trim(),
        doc_no: docNo.trim() || undefined,
        issuer: issuer.trim() || undefined,
        effective_date: effectiveDate.trim() || undefined,
        create_new: true,
      });
    },
    onSuccess: async (result) => {
      toast({
        title: "政策已导入（draft 版本）",
        description: "文档 #" + result.document_id + " · 版本 #" + result.version_id + " · 新增条款 " + result.diff.added.length + " 条",
        variant: "success",
      });
      setFile(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
      await refreshPolicy(result);
    },
    onError: (mutationError: unknown) => {
      toast({ title: "政策导入失败", description: errorMessage(mutationError), variant: "error", ...errorToastExtras(mutationError) });
    },
  });

  const addVersionMutation = useMutation({
    mutationFn: () => {
      if (!versionFile || !documentId) throw new Error("请选择新版本文件");
      return api.uploadPolicyVersion({ documentId, file: versionFile, version_label: versionLabel.trim() || undefined });
    },
    onSuccess: async (result) => {
      toast({ title: "新版本已导入", description: "版本 #" + result.version_id + "（draft），可查看差异后发布", variant: "success" });
      setVersionFile(null);
      setVersionLabel("");
      if (versionFileRef.current) versionFileRef.current.value = "";
      await refreshPolicy(result);
    },
    onError: (mutationError: unknown) => {
      toast({ title: "版本导入失败", description: errorMessage(mutationError), variant: "error", ...errorToastExtras(mutationError) });
    },
  });

  const publishMutation = useMutation({
    mutationFn: (id: number) => api.publishPolicyVersion(id),
    onSuccess: async (result) => {
      toast({
        title: "版本已发布",
        description: "当前发布版本 #" + String(result.current_version_id ?? "") + "；旧版归档并写审计日志。",
        variant: "success",
      });
      await refreshPolicy();
    },
    onError: (mutationError: unknown) => {
      toast({ title: "发布失败", description: errorMessage(mutationError), variant: "error", ...errorToastExtras(mutationError) });
    },
  });

  const rollbackMutation = useMutation({
    mutationFn: (targetVersionId: number) => {
      if (!documentId) throw new Error("未选择文档");
      return api.rollbackPolicyDocument(documentId, targetVersionId);
    },
    onSuccess: async () => {
      toast({ title: "已回滚到目标版本", description: "当前版本归档、目标版本恢复发布（单事务 + 审计）。", variant: "success" });
      await refreshPolicy();
    },
    onError: (mutationError: unknown) => {
      toast({ title: "回滚失败", description: errorMessage(mutationError), variant: "error", ...errorToastExtras(mutationError) });
    },
  });

  const handleSearch = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSubmittedKeyword(keyword.trim());
  };

  if (documentsQuery.isLoading) return <LoadingBlock rows={5} />;
  if (documentsQuery.isError) return <ErrorState error={documentsQuery.error} onRetry={() => void documentsQuery.refetch()} />;

  const busy = publishMutation.isPending || rollbackMutation.isPending;

  return (
    <div>
      <PageHeader
        eyebrow="管理端 · 政策库"
        title="政策文档与版本管理"
        description="上传/导入政策文件 → 查看条款差异 → 发布或回滚；发布/回滚在单事务内完成并失效检索缓存。仅管理员可操作。"
        badges={
          <>
            <Badge variant="info">{documents.length} 份文档</Badge>
            <Badge variant="outline">POST /api/policy/documents</Badge>
            <Badge variant="brand">仅 admin</Badge>
          </>
        }
      />

      <div className="grid gap-4 lg:grid-cols-5">
        <Card className="lg:col-span-2">
          <CardHeader className="flex-row items-center justify-between pb-2">
            <CardTitle>文档列表</CardTitle>
            <Badge variant="outline">pack</Badge>
          </CardHeader>
          <CardContent className="space-y-2">
            {documents.length === 0 ? (
              <EmptyState title="政策库为空" description="当前库内没有政策文档；用右侧「导入政策文件」上传 .md/.pdf/.docx 即可创建首个 draft 版本。" />
            ) : (
              documents.map((document) => (
                <button
                  key={document.id}
                  type="button"
                  onClick={() => {
                    setDocumentId(document.id);
                    setVersionId(null);
                  }}
                  className={cn(
                    "w-full rounded-lg border px-3 py-2.5 text-left transition-colors",
                    document.id === documentId
                      ? "border-teal/40 bg-teal-soft/60"
                      : "border-line/70 bg-surface-2/30 hover:border-line-strong hover:bg-surface-2/60",
                  )}
                >
                  <div className="flex items-start justify-between gap-2">
                    <p className="text-xs font-medium leading-relaxed text-ink">{document.title}</p>
                    <PolicyStatusPill status={document.status} />
                  </div>
                  <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[10px] text-muted">
                    <span>{PACK_LABELS[document.pack] ?? document.pack}</span>
                    <span>·</span>
                    <span>{document.doc_no ?? "无文号"}</span>
                    {document.version_count !== undefined ? <span>· {document.version_count} 个版本</span> : null}
                  </p>
                </button>
              ))
            )}
          </CardContent>
        </Card>

        <div className="space-y-4 lg:col-span-3">
          <Card>
            <CardHeader className="flex-row items-start justify-between gap-3 pb-2">
              <div>
                <CardTitle>{selectedDocument?.title ?? "选择文档"}</CardTitle>
                <p className="mt-1 text-xs text-muted">
                  {selectedDocument?.doc_no ?? "—"} · {selectedDocument?.issuer ?? "—"} · 生效 {selectedDocument?.effective_date ? formatDate(selectedDocument.effective_date) : "未定"}
                </p>
              </div>
              <Badge variant="outline">版本历史</Badge>
            </CardHeader>
            <CardContent className="px-0 pb-2 pt-1">
              {versionsQuery.isLoading ? <LoadingBlock rows={2} className="px-5" /> : null}
              {versionsQuery.data && versionsQuery.data.items.length === 0 ? (
                <EmptyState className="mx-5" title="暂无版本" description="该文档还没有导入任何版本。" />
              ) : null}
              {versionsQuery.data && versionsQuery.data.items.length > 0 ? (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>版本</TableHead>
                      <TableHead>状态</TableHead>
                      <TableHead>条款 / 表</TableHead>
                      <TableHead>发布时间</TableHead>
                      <TableHead className="text-right">操作</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {versionsQuery.data.items.map((version) => (
                      <TableRow key={version.id} className={cn(version.id === versionId && "bg-teal-soft/30")} onClick={() => setVersionId(version.id)}>
                        <TableCell>
                          <button type="button" className="text-left text-xs font-medium text-ink hover:text-teal">
                            {version.version_label}
                          </button>
                          <p className="mt-0.5 font-mono text-[10px] text-muted">v{version.id} · {version.source_filename ?? "—"}</p>
                        </TableCell>
                        <TableCell>
                          <PolicyStatusPill status={version.status} />
                        </TableCell>
                        <TableCell className="tabular text-xs">
                          {version.clause_count ?? "—"} / {version.table_count ?? "—"}
                        </TableCell>
                        <TableCell className="text-xs">{version.published_at ? formatDate(version.published_at) : "—"}</TableCell>
                        <TableCell className="text-right">
                          {version.status === "published" ? (
                            <Badge variant="ok">当前发布</Badge>
                          ) : (
                            <Button
                              variant="outline"
                              size="sm"
                              disabled={busy}
                              onClick={(event) => {
                                event.stopPropagation();
                                if (version.status === "archived") rollbackMutation.mutate(version.id);
                                else publishMutation.mutate(version.id);
                              }}
                            >
                              {busy ? <Loader2 className="size-3 animate-spin" /> : version.status === "archived" ? <RotateCcw className="size-3" /> : <BookOpenCheck className="size-3" />}
                              {version.status === "archived" ? "回滚" : "发布"}
                            </Button>
                          )}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              ) : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex-row items-center justify-between pb-2">
              <div>
                <CardTitle className="flex items-center gap-1.5">
                  <FileDiff className="size-4 text-amber" />
                  条款差异
                </CardTitle>
                <p className="mt-1 text-xs text-muted">{selectedVersion ? "版本 " + selectedVersion.version_label : "选择版本查看差异"}</p>
              </div>
              {diffQuery.data ? <Badge variant="warn">影响 pack：{diffQuery.data.affected_packs.join(" / ") || "无"}</Badge> : null}
            </CardHeader>
            <CardContent>
              {diffQuery.isLoading ? <LoadingBlock rows={2} /> : null}
              {diffQuery.isError ? <EmptyState title="差异不可用" description="该版本尚未生成差异，或没有可对比的上一版本。" /> : null}
              {diffQuery.data ? (
                <div className="grid gap-3 sm:grid-cols-2">
                  <DiffBlock title="新增条款" tone="ok" items={diffQuery.data.added} />
                  <DiffBlock title="删除条款" tone="danger" items={diffQuery.data.removed} />
                  <div className="sm:col-span-2">
                    <p className="text-xs font-medium text-ink">修改条款（{diffQuery.data.changed.length}）</p>
                    <ul className="mt-1.5 space-y-2">
                      {diffQuery.data.changed.map((change) => (
                        <li key={change.clause_key} className="rounded-lg border border-amber/25 bg-amber-soft/40 px-3 py-2">
                          <p className="font-mono text-[10px] text-muted">{change.clause_key}</p>
                          <p className="mt-1 text-xs leading-relaxed text-muted line-through decoration-danger/40">{change.old}</p>
                          <p className="mt-0.5 text-xs leading-relaxed text-ink">{change.new}</p>
                          {change.numeric_changes.length > 0 ? (
                            <div className="mt-1 flex flex-wrap gap-1">
                              {change.numeric_changes.map((numeric, index) => (
                                <Badge key={index} variant="warn" className="font-mono text-[10px]">
                                  {JSON.stringify(numeric)}
                                </Badge>
                              ))}
                            </div>
                          ) : null}
                        </li>
                      ))}
                    </ul>
                    {diffQuery.data.rule_hints && diffQuery.data.rule_hints.length > 0 ? (
                      <div className="mt-2 rounded-lg border border-line/70 bg-surface-2/40 px-3 py-2">
                        <p className="text-[11px] font-medium text-ink">规则同步提示（不自动修改规则 JSON）</p>
                        {diffQuery.data.rule_hints.map((hint) => (
                          <p key={hint.file} className="mt-0.5 text-[10px] leading-relaxed text-muted">
                            {hint.pack} → {hint.file}：{hint.note}
                          </p>
                        ))}
                      </div>
                    ) : null}
                  </div>
                </div>
              ) : null}
            </CardContent>
          </Card>
        </div>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="flex items-center gap-1.5">
              <UploadCloud className="size-4 text-teal" />
              导入政策文件（新建文档）
            </CardTitle>
            <p className="text-xs text-muted">multipart：file + pack/title/doc_no/issuer/effective_date；仅管理员。</p>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="grid gap-2 sm:grid-cols-2">
              <div className="space-y-1">
                <Label htmlFor="policy-pack">pack</Label>
                <select
                  id="policy-pack"
                  value={pack}
                  onChange={(event) => setPack(event.target.value)}
                  className="h-10 w-full rounded-lg border border-line bg-surface px-3 text-sm text-ink"
                >
                  {PACK_OPTIONS.map((option) => (
                    <option key={option} value={option}>
                      {PACK_LABELS[option] ?? option}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1">
                <Label htmlFor="policy-title">title *</Label>
                <Input id="policy-title" value={title} onChange={(event) => setTitle(event.target.value)} />
              </div>
              <div className="space-y-1">
                <Label htmlFor="policy-docno">doc_no</Label>
                <Input id="policy-docno" value={docNo} onChange={(event) => setDocNo(event.target.value)} />
              </div>
              <div className="space-y-1">
                <Label htmlFor="policy-issuer">issuer</Label>
                <Input id="policy-issuer" value={issuer} onChange={(event) => setIssuer(event.target.value)} />
              </div>
              <div className="space-y-1">
                <Label htmlFor="policy-date">effective_date</Label>
                <Input id="policy-date" type="date" value={effectiveDate} onChange={(event) => setEffectiveDate(event.target.value)} />
              </div>
              <div className="space-y-1">
                <Label htmlFor="policy-file">文件 *（.pdf / .docx / .md）</Label>
                <input
                  id="policy-file"
                  ref={fileInputRef}
                  type="file"
                  accept=".pdf,.docx,.md"
                  onChange={(event) => setFile(event.target.files?.[0] ?? null)}
                  className="block w-full text-xs text-muted file:mr-2 file:rounded-md file:border file:border-line file:bg-surface-2 file:px-2 file:py-1.5 file:text-xs file:text-ink-soft"
                />
              </div>
            </div>
            <Button variant="teal" onClick={() => uploadMutation.mutate()} disabled={uploadMutation.isPending || !file}>
              {uploadMutation.isPending ? <Loader2 className="size-4 animate-spin" /> : <FileUp className="size-4" />}
              导入并创建 draft 版本
            </Button>
            <FieldHint>导入后为 draft，需要显式发布；发布前可先查看差异。同名 doc_no 重复导入会返回 409。</FieldHint>
          </CardContent>
        </Card>

        <div className="space-y-4">
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="flex items-center gap-1.5">
                <UploadCloud className="size-4 text-amber" />
                给当前文档加新版本
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <Input
                  value={versionLabel}
                  onChange={(event) => setVersionLabel(event.target.value)}
                  placeholder="版本标签（可选）"
                  className="h-9 flex-1"
                  aria-label="版本标签"
                />
                <input
                  ref={versionFileRef}
                  type="file"
                  accept=".pdf,.docx,.md"
                  onChange={(event) => setVersionFile(event.target.files?.[0] ?? null)}
                  className="text-xs text-muted"
                />
                <Button variant="outline" size="sm" onClick={() => addVersionMutation.mutate()} disabled={addVersionMutation.isPending || !versionFile || !documentId}>
                  {addVersionMutation.isPending ? <Loader2 className="size-3 animate-spin" /> : null}
                  上传新版本
                </Button>
              </div>
              <FieldHint>需要先选择一个文档；上传后自动计算与当前发布版本的差异。</FieldHint>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-2">
              <CardTitle>政策检索</CardTitle>
              <p className="mt-1 text-xs text-muted">GET /api/policy/search；管理员可选 published / archived / all / 版本号。</p>
            </CardHeader>
            <CardContent>
              <form className="flex flex-wrap gap-2" onSubmit={handleSearch}>
                <div className="relative min-w-40 flex-1">
                  <Search className="absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-muted" />
                  <Input value={keyword} onChange={(event) => setKeyword(event.target.value)} className="pl-8" aria-label="政策检索关键词" />
                </div>
                <select
                  value={searchVersion}
                  onChange={(event) => setSearchVersion(event.target.value)}
                  className="h-10 rounded-lg border border-line bg-surface px-3 text-sm text-ink"
                  aria-label="检索版本范围"
                >
                  <option value="published">published</option>
                  <option value="archived">archived</option>
                  <option value="all">all</option>
                </select>
                <Button type="submit" variant="primary">
                  检索
                </Button>
              </form>
              {searchQuery.isFetching ? <p className="mt-2 text-xs text-muted">检索中…</p> : null}
              {submittedKeyword && searchQuery.data ? (
                <ul className="mt-3 space-y-2">
                  {searchQuery.data.hits.map((hit) => (
                    <li key={hit.chunk_id} className="rounded-lg border border-line/70 bg-surface-2/30 px-3 py-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge variant="info" className="text-[10px]">{hit.clause ?? hit.clause_key}</Badge>
                        <span className="text-[10px] text-muted">{hit.title}</span>
                        <span className="ml-auto text-[10px] tabular text-muted">score {formatNumber(hit.score, 2)}</span>
                      </div>
                      <p className="mt-1 text-xs leading-relaxed text-ink-soft">{hit.snippet}</p>
                    </li>
                  ))}
                  {searchQuery.data.hits.length === 0 ? <EmptyState title="没有命中条款" description="换一个关键词，或确认该版本已发布/存在。" /> : null}
                </ul>
              ) : null}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}

function DiffBlock({ title, tone, items }: { title: string; tone: "ok" | "danger"; items: string[] }) {
  return (
    <div>
      <p className="text-xs font-medium text-ink">
        {title}（{items.length}）
      </p>
      <ul className="mt-1.5 space-y-1">
        {items.length === 0 ? <li className="text-[11px] text-muted">无</li> : null}
        {items.map((key) => (
          <li
            key={key}
            className={cn(
              "rounded border px-2 py-1 font-mono text-[10px]",
              tone === "ok" ? "border-ok/25 bg-ok-soft/60 text-ok" : "border-danger/25 bg-danger-soft/50 text-danger",
            )}
          >
            {key}
          </li>
        ))}
      </ul>
    </div>
  );
}
