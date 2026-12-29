/**
 * TanStack Query 封装（D2：全部直连真实 API；mock 仅在 VITE_USE_MOCK=1 时兜底）。
 *
 * P0（2026-12 复核）：所有 queryKey 都是带 userId 的工厂函数。
 * 共享终端上一个账号登出、下一个账号登录时，缓存键天然不同，配合 AuthProvider 的
 * queryClient.clear() 双保险，避免"看到上一个人的成绩"。
 */
import { useQuery } from "@tanstack/react-query";

import * as api from "@/lib/api";
import type { WorkloadQuery } from "@/lib/api";
import { useAuth } from "@/providers/auth-provider";

/** 当前登录用户的缓存命名空间；未登录为 null（个人数据查询同时会被禁用）。 */
export function useUserId(): string | null {
  const { user } = useAuth();
  return user?.user_id ?? null;
}

export const queryKeys = {
  me: (userId: string | null) => ["auth", "me", userId] as const,
  studentProfile: (userId: string | null) => ["student", "profile", userId] as const,
  studentSutuo: (userId: string | null) => ["student", "sutuo", userId] as const,
  studentAcademic: (userId: string | null) => ["student", "academic", userId] as const,
  teacherOverview: (userId: string | null) => ["teacher", "overview", userId] as const,
  workloadRules: (userId: string | null) => ["teacher", "workload", "rules", userId] as const,
  workload: (userId: string | null, query: WorkloadQuery) =>
    ["teacher", "workload", userId, query] as const,
  teacherRules: (userId: string | null, keyword: string) =>
    ["teacher", "rules", userId, keyword] as const,
  guidance: (userId: string | null, task: string) => ["policy", "guidance", userId, task] as const,
  policyDocuments: (userId: string | null) => ["policy", "documents", userId] as const,
  policyVersions: (userId: string | null, documentId: number) =>
    ["policy", "documents", userId, documentId, "versions"] as const,
  policyDiff: (userId: string | null, versionId: number) =>
    ["policy", "versions", userId, versionId, "diff"] as const,
  policySearch: (userId: string | null, keyword: string, version: string) =>
    ["policy", "search", userId, keyword, version] as const,
  evalSummary: (userId: string | null) => ["admin", "eval", "summary", userId] as const,
  runs: (userId: string | null) => ["admin", "runs", userId] as const,
  audit: (userId: string | null) => ["admin", "audit", userId] as const,
};

export function useStudentProfile() {
  const userId = useUserId();
  return useQuery({
    queryKey: queryKeys.studentProfile(userId),
    queryFn: api.fetchStudentProfile,
    enabled: userId !== null,
  });
}

export function useStudentSutuo() {
  const userId = useUserId();
  return useQuery({
    queryKey: queryKeys.studentSutuo(userId),
    queryFn: api.fetchStudentSutuo,
    enabled: userId !== null,
  });
}

export function useStudentAcademic() {
  const userId = useUserId();
  return useQuery({
    queryKey: queryKeys.studentAcademic(userId),
    queryFn: api.fetchStudentAcademic,
    enabled: userId !== null,
  });
}

export function useTeacherOverview() {
  const userId = useUserId();
  return useQuery({
    queryKey: queryKeys.teacherOverview(userId),
    queryFn: api.fetchTeacherOverview,
    enabled: userId !== null,
  });
}

export function useTeacherWorkload(query: WorkloadQuery, enabled = true) {
  const userId = useUserId();
  return useQuery({
    queryKey: queryKeys.workload(userId, query),
    queryFn: () => api.fetchTeacherWorkload(query),
    enabled: enabled && userId !== null,
  });
}

export function useWorkloadRules() {
  const userId = useUserId();
  return useQuery({
    queryKey: queryKeys.workloadRules(userId),
    queryFn: api.fetchWorkloadRules,
    staleTime: Infinity,
    enabled: userId !== null,
  });
}

export function useTeacherRules(keyword: string) {
  const userId = useUserId();
  return useQuery({
    queryKey: queryKeys.teacherRules(userId, keyword),
    queryFn: () => api.fetchTeacherRules(keyword),
    enabled: userId !== null,
  });
}

export function useGuidance(task: string) {
  const userId = useUserId();
  return useQuery({
    queryKey: queryKeys.guidance(userId, task),
    queryFn: () => api.fetchTeacherGuidance(task),
    enabled: userId !== null,
  });
}

export function usePolicyDocuments() {
  const userId = useUserId();
  return useQuery({
    queryKey: queryKeys.policyDocuments(userId),
    queryFn: api.fetchPolicyDocuments,
    enabled: userId !== null,
  });
}

export function usePolicyVersions(documentId: number | null) {
  const userId = useUserId();
  return useQuery({
    queryKey: queryKeys.policyVersions(userId, documentId ?? 0),
    queryFn: () => api.fetchPolicyVersions(documentId as number),
    enabled: userId !== null && documentId !== null,
  });
}

export function usePolicyDiff(versionId: number | null, enabled = true) {
  const userId = useUserId();
  return useQuery({
    queryKey: queryKeys.policyDiff(userId, versionId ?? 0),
    queryFn: () => api.fetchPolicyDiff(versionId as number),
    enabled: enabled && userId !== null && versionId !== null,
    retry: false,
  });
}

export function usePolicySearch(keyword: string, version = "published") {
  const userId = useUserId();
  return useQuery({
    queryKey: queryKeys.policySearch(userId, keyword, version),
    queryFn: () => api.searchPolicy(keyword, version),
    enabled: userId !== null && keyword.trim().length > 0,
  });
}

export function useEvalSummary() {
  const userId = useUserId();
  return useQuery({
    queryKey: queryKeys.evalSummary(userId),
    queryFn: api.fetchEvalSummary,
    enabled: userId !== null,
  });
}

export function useAdminRuns() {
  const userId = useUserId();
  return useQuery({
    queryKey: queryKeys.runs(userId),
    queryFn: () => api.fetchAdminRuns(50),
    enabled: userId !== null,
  });
}

export function useAdminAudit() {
  const userId = useUserId();
  return useQuery({
    queryKey: queryKeys.audit(userId),
    queryFn: () => api.fetchAdminAudit(50),
    enabled: userId !== null,
  });
}
