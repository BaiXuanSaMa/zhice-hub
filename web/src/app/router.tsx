import { QualityPage } from "@/pages/student/quality";
import { ClaimsPage } from "@/pages/teacher/claims";
import { TrialPage } from "@/pages/trial";
import { createBrowserRouter } from "react-router-dom";
import type { RouteObject } from "react-router-dom";

import { RequireRole } from "@/components/auth/require-role";
import { RouteErrorBoundary } from "@/components/common/route-error-boundary";
import { AppShell } from "@/components/layout/app-shell";
import { AdminEvalPage } from "@/pages/admin/eval";
import { AdminPolicyPage } from "@/pages/admin/policy";
import { LandingPage } from "@/pages/landing";
import { LoginPage } from "@/pages/login";
import { NotFoundPage } from "@/pages/not-found";
import { StudentDashboardPage } from "@/pages/student/dashboard";
import { StudentPlanPage } from "@/pages/student/plan";
import { TeacherGuidancePage } from "@/pages/teacher/guidance";
import { TeacherOverviewPage } from "@/pages/teacher/overview";
import { TeacherReviewPage } from "@/pages/teacher/review";
import { WorkloadSummaryPage } from "@/pages/teacher/workload-summary";
import { TeacherWorkloadPage } from "@/pages/teacher/workload";
import { TeacherWorkloadHome } from "@/pages/teacher/workload-rules";

/**
 * 路由表（契约 §6）+ 角色守卫：
 * - /、/login 公开；匿名问答入口在落地页 #ask-policy（不新增契约外路由）
 * - 学生页仅 student；教师页 teacher/admin；管理页仅 admin
 * - 根路由与 AppShell 子路由各挂中文 errorElement：组件抛错时给出中文提示与 request_id，
 *   而不是 React Router 默认的整页英文报错
 */
export const routes: RouteObject[] = [
  { path: "/", element: <LandingPage />, errorElement: <RouteErrorBoundary /> },
  { path: "/activate", element: <TrialPage />, errorElement: <RouteErrorBoundary /> },
  { path: "/login", element: <LoginPage />, errorElement: <RouteErrorBoundary /> },
  {
    element: <AppShell />,
    errorElement: <RouteErrorBoundary />,
    children: [
      { path: "/admin/trial", element: <RequireRole roles={["admin"]}><TrialPage admin /></RequireRole> },
      {
        path: "/student",
        element: (
          <RequireRole roles={["student"]}>
            <StudentDashboardPage />
          </RequireRole>
        ),
      },
      {
        path: "/student/quality",
        element: <RequireRole roles={["student"]}><QualityPage /></RequireRole>,
      },
      {
        path: "/student/plan",
        element: (
          <RequireRole roles={["student"]}>
            <StudentPlanPage />
          </RequireRole>
        ),
      },
      {
        path: "/teacher",
        element: (
          <RequireRole roles={["teacher", "admin"]}>
            <TeacherOverviewPage />
          </RequireRole>
        ),
      },
      {
        path: "/teacher/review",
        element: (
          <RequireRole roles={["teacher", "admin"]}>
            <TeacherReviewPage />
          </RequireRole>
        ),
      },
      {
        path: "/teacher/claims",
        element: <RequireRole roles={["teacher"]}><ClaimsPage /></RequireRole>,
      },
      {
        path: "/teacher/workload/summary",
        element: <RequireRole roles={["teacher", "admin"]}><WorkloadSummaryPage /></RequireRole>,
      },
      {
        path: "/teacher/workload",
        element: <RequireRole roles={["teacher", "admin"]}><TeacherWorkloadHome /></RequireRole>,
      },
      {
        path: "/teacher/workload/personal",
        element: (
          <RequireRole roles={["teacher", "admin"]}>
            <TeacherWorkloadPage />
          </RequireRole>
        ),
      },
      {
        path: "/teacher/guidance",
        element: (
          <RequireRole roles={["teacher", "admin"]}>
            <TeacherGuidancePage />
          </RequireRole>
        ),
      },
      {
        path: "/admin/policy",
        element: (
          <RequireRole roles={["admin"]}>
            <AdminPolicyPage />
          </RequireRole>
        ),
      },
      {
        path: "/admin/eval",
        element: (
          <RequireRole roles={["admin"]}>
            <AdminEvalPage />
          </RequireRole>
        ),
      },
    ],
  },
  { path: "*", element: <NotFoundPage />, errorElement: <RouteErrorBoundary /> },
];

export const router = createBrowserRouter(routes);
