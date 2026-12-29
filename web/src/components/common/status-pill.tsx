import { Badge } from "@/components/ui/badge";
import {
  EXCLUDED_REASON_LABELS,
  POLICY_STATUS_LABELS,
  RISK_LABELS,
  VERDICT_LABELS,
} from "@/lib/labels";
import type { ExcludedReason, PolicyStatus, ReviewVerdict, RiskLevel } from "@/lib/types";

export function RiskPill({ level }: { level: RiskLevel }) {
  const variant = level === "ok" ? "ok" : level === "watch" ? "warn" : "danger";
  return <Badge variant={variant}>{RISK_LABELS[level]}</Badge>;
}

export function VerdictPill({ verdict }: { verdict: ReviewVerdict }) {
  const variant = verdict === "pass" ? "ok" : verdict === "warn" ? "warn" : "danger";
  return <Badge variant={variant}>{VERDICT_LABELS[verdict]}</Badge>;
}

export function PolicyStatusPill({ status }: { status: PolicyStatus }) {
  const variant = status === "published" ? "ok" : status === "draft" ? "info" : "neutral";
  return <Badge variant={variant}>{POLICY_STATUS_LABELS[status]}</Badge>;
}

export function ExcludedPill({ reason }: { reason: ExcludedReason | null }) {
  if (!reason) return null;
  return (
    <Badge variant="warn" title={EXCLUDED_REASON_LABELS[reason]}>
      {EXCLUDED_REASON_LABELS[reason]}
    </Badge>
  );
}
