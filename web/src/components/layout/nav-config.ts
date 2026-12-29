import {
  BookOpenCheck,
  ClipboardCheck,
  Gauge,
  GraduationCap,
  LayoutDashboard,
  LineChart,
  ListChecks,
  Target,
  Users,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

import type { Role } from "@/lib/types";

export interface NavItem {
  to: string;
  label: string;
  description: string;
  icon: LucideIcon;
}

export interface NavGroup {
  id: string;
  label: string;
  hint: string;
  roles: Role[];
  items: NavItem[];
}

/** 侧栏导航（契约 §6 路由表 + CR-05/CR-06：按角色过滤，不提供越权入口）。 */
export const NAV_GROUPS: NavGroup[] = [
  {
    id: "student",
    label: "学生端",
    hint: "学生",
    roles: ["student"],
    items: [
      { to: "/student", label: "学生工作台", description: "素拓概览、缺口诊断与智能问答", icon: LayoutDashboard },
      { to: "/student/plan", label: "学分规划", description: "缺口诊断、补分路径", icon: Target },
    ],
  },
  {
    id: "teacher",
    label: "教师工作台",
    hint: "教师 / 管理员",
    roles: ["teacher", "admin"],
    items: [
      { to: "/teacher/workload", label: "指导工作量", description: "逐项核算、上限与去重", icon: ListChecks },
      { to: "/teacher", label: "学院概览", description: "进度看板与跟进名单", icon: Gauge },
      { to: "/teacher/review", label: "材料初审", description: "规则复算、条款依据与话术", icon: ClipboardCheck },
      { to: "/teacher/guidance", label: "工作指引", description: "办事流程与材料清单", icon: GraduationCap },
    ],
  },
  {
    id: "admin",
    label: "管理端",
    hint: "仅管理员",
    roles: ["admin"],
    items: [
      { to: "/admin/trial", label: "试用邀请", description: "分配身份与学院", icon: Users },
      { to: "/admin/policy", label: "政策库", description: "版本、差异、发布与回滚", icon: BookOpenCheck },
      { to: "/admin/eval", label: "评测看板", description: "检索/答案/成本指标", icon: LineChart },
    ],
  },
];

export function navGroupsForRole(role: Role | null): NavGroup[] {
  if (!role) return [];
  return NAV_GROUPS.filter((group) => group.roles.includes(role));
}

export interface RouteMeta {
  title: string;
  group: string;
  description: string;
}

/** 顶栏面包屑与 document.title。 */
export const ROUTE_META: Record<string, RouteMeta> = {
  "/": { title: "智策中枢 · 落地页", group: "公开", description: "学生办事与素拓学分一站式问答" },
  "/login": { title: "登录", group: "公开", description: "学生 / 教师 / 管理员登录，或匿名先问制度" },
  "/student": { title: "学生工作台", group: "学生端", description: "素拓概览、缺口诊断与智能问答" },
  "/student/plan": { title: "学分规划", group: "学生端", description: "缺口诊断与补分路径" },
  "/teacher": { title: "学院概览", group: "教师工作台", description: "进度看板与预警名单" },
  "/teacher/review": { title: "材料初审", group: "教师工作台", description: "规则复算、条款依据与回复话术" },
  "/teacher/workload": { title: "指导工作量", group: "教师工作台", description: "逐项核算、4 项上限与同作品去重" },
  "/teacher/guidance": { title: "工作指引", group: "教师工作台", description: "办事流程、材料清单与风险提示" },
  "/admin/trial": { title: "试用邀请", group: "管理端", description: "账号与身份分配" },
  "/admin/policy": { title: "政策库", group: "管理端", description: "文档、版本、差异与发布回滚" },
  "/admin/eval": { title: "评测看板", group: "管理端", description: "检索、答案与成本指标" },
};

export function routeMeta(pathname: string): RouteMeta {
  return ROUTE_META[pathname] ?? { title: "页面未找到", group: "智策中枢", description: "" };
}

export const APP_VERSION = "开源预览版";
