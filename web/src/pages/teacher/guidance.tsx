import { BookMarked, Clock, FileStack, ListChecks, ShieldAlert, Wrench } from "lucide-react";
import { useState } from "react";

import { CitationList } from "@/components/common/citation-list";
import { ErrorState } from "@/components/common/error-state";
import { LoadingBlock } from "@/components/common/loading-block";
import { PageHeader } from "@/components/layout/page-header";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useGuidance } from "@/hooks/queries";
import { keyOf } from "@/lib/format";

const PLAYBOOKS = [
  { id: "sutuo_activity_apply", label: "素拓活动申报" },
  { id: "sutuo_credit_review", label: "材料审核认定" },
  { id: "workload_statistics", label: "教师工作量统计" },
  { id: "dachuang_closeout", label: "大创结题" },
];

export function TeacherGuidancePage() {
  const [task, setTask] = useState(PLAYBOOKS[0]?.id ?? "sutuo_activity_apply");
  const { data, isLoading, isError, error, refetch } = useGuidance(task);

  return (
    <div>
      <PageHeader
        eyebrow="教师工作台 · 工作指引"
        title="办事流程与材料清单"
        description="四类高频事项的步骤、时限、材料与风险提示；每一步都绑定条款出处，可直接作为办事清单转发。"
        badges={
          <>
            <Badge variant="info">GET /api/policy/guidance</Badge>
            {data?.matched_keywords && data.matched_keywords.length > 0 ? (
              <Badge variant="outline">命中：{data.matched_keywords.join(" / ")}</Badge>
            ) : null}
          </>
        }
      />

      <Tabs value={task} onValueChange={setTask} className="mb-4">
        <TabsList className="w-full justify-start sm:w-auto">
          {PLAYBOOKS.map((playbook) => (
            <TabsTrigger key={playbook.id} value={playbook.id}>
              {playbook.label}
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>

      {isLoading ? <LoadingBlock rows={4} /> : null}
      {isError ? <ErrorState error={error} onRetry={() => void refetch()} /> : null}

      {data ? (
        <div className="grid gap-4 lg:grid-cols-3">
          <Card className="lg:col-span-2">
            <CardHeader className="flex-row items-start justify-between gap-3">
              <div>
                <CardTitle>{data.title}</CardTitle>
                <p className="mt-1 text-xs text-muted">适用对象：{data.audience}</p>
              </div>
              {data.deadline ? (
                <Badge variant="warn" className="max-w-56 gap-1 whitespace-normal text-left leading-relaxed">
                  <Clock className="size-3 shrink-0" />
                  {data.deadline}
                </Badge>
              ) : null}
            </CardHeader>
            <CardContent>
              <ol className="relative">
                {data.steps.map((step, index) => (
                  <li key={keyOf(step.title, index)} className="relative flex gap-3 pb-5 last:pb-0">
                    <span className="absolute left-[13px] top-8 h-[calc(100%-1.5rem)] w-px bg-line last:hidden" aria-hidden="true" />
                    <span className="z-10 flex size-7 shrink-0 items-center justify-center rounded-full border border-teal/30 bg-teal-soft font-serif text-xs font-semibold text-teal">
                      {index + 1}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="text-sm font-medium text-ink">{step.title}</p>
                        {step.deadline ? <Badge variant="neutral">{step.deadline}</Badge> : null}
                        {step.tool ? (
                          <Badge variant="info" className="gap-1 font-mono text-[10px]">
                            <Wrench className="size-2.5" />
                            {step.tool}
                          </Badge>
                        ) : null}
                      </div>
                      <p className="mt-1 text-xs leading-relaxed text-muted">{step.detail}</p>
                      <div className="mt-1.5 flex flex-wrap items-center gap-1">
                        {step.materials.map((material, materialIndex) => (
                          <Badge key={keyOf(material, materialIndex)} variant="outline" className="gap-1 text-[10px]">
                            <FileStack className="size-2.5" />
                            {material}
                          </Badge>
                        ))}
                        {step.clause_refs.map((reference, referenceIndex) => (
                          <Badge key={keyOf(reference, referenceIndex)} variant="neutral" className="text-[10px]">
                            {reference}
                          </Badge>
                        ))}
                      </div>
                    </div>
                  </li>
                ))}
              </ol>
            </CardContent>
          </Card>

          <div className="space-y-4">
            <Card className="border-amber/25 bg-amber-soft/40">
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-1.5">
                  <ShieldAlert className="size-4 text-amber" />
                  风险提示
                </CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="space-y-2">
                  {data.risks.map((risk, riskIndex) => (
                    <li key={keyOf(risk, riskIndex)} className="flex items-start gap-2 text-xs leading-relaxed text-ink-soft">
                      <span className="mt-1.5 size-1.5 shrink-0 rounded-full bg-amber" />
                      {risk}
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-1.5">
                  <ListChecks className="size-4 text-teal" />
                  相关工具
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-xs leading-relaxed text-muted">
                <p>· sutuo_calc：按计分表计算学分并给出条款</p>
                <p>· sutuo_diff：新旧办法并列对照</p>
                <p>· teacher_workload：工作量逐项核算</p>
                <p>· policy_search：条款原文检索</p>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-1.5">
                  <BookMarked className="size-4 text-brand" />
                  条款出处
                </CardTitle>
              </CardHeader>
              <CardContent>
                <CitationList citations={data.citations} emptyText="本指引引用通用条款" />
                {data.warnings && data.warnings.length > 0 ? (
                  <ul className="mt-2 space-y-1">
                    {data.warnings.map((warning, warningIndex) => (
                      <li key={keyOf(warning, warningIndex)} className="text-[11px] text-amber">
                        · {warning}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </CardContent>
            </Card>
          </div>
        </div>
      ) : null}
    </div>
  );
}
