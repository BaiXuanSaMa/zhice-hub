import type { ReactNode } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";
import { ShieldAlert } from "lucide-react";

import { LoadingBlock } from "@/components/common/loading-block";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ROLE_HOME, ROLE_LABELS } from "@/lib/labels";
import type { Role } from "@/lib/types";
import { useAuth } from "@/providers/auth-provider";

export interface RequireRoleProps {
  roles: Role[];
  children: ReactNode;
}

/** 路由守卫：未登录 → /login；角色不符 → 403 页面（CR-05/CR-06：前端不提供越权入口）。 */
export function RequireRole({ roles, children }: RequireRoleProps) {
  const { user, status } = useAuth();
  const location = useLocation();

  if (status === "loading") {
    return (
      <div className="py-10">
        <LoadingBlock rows={3} />
      </div>
    );
  }
  if (!user) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  if (!roles.includes(user.role)) {
    return <ForbiddenState actual={user.role} required={roles} />;
  }
  return <>{children}</>;
}

function ForbiddenState({ actual, required }: { actual: Role; required: Role[] }) {
  return (
    <Card className="mx-auto mt-10 max-w-lg p-8 text-center">
      <span className="mx-auto flex size-12 items-center justify-center rounded-2xl bg-danger-soft text-danger">
        <ShieldAlert className="size-6" />
      </span>
      <p className="mt-4 font-mono text-xs tracking-[0.3em] text-muted">403 FORBIDDEN</p>
      <h1 className="mt-1 font-serif text-xl font-semibold text-ink">当前角色无权访问该页面</h1>
      <p className="mt-2 text-sm leading-relaxed text-muted">
        当前登录角色为「{ROLE_LABELS[actual]}」。该页面仅对
        {required.map((role) => `「${ROLE_LABELS[role]}」`).join("、")}开放；前端不提供越权入口，
        服务端也会返回 403 并写审计日志。
      </p>
      <div className="mt-3 flex flex-wrap justify-center gap-1.5">
        <Badge variant="danger">实际角色：{ROLE_LABELS[actual]}</Badge>
        {required.map((role) => (
          <Badge key={role} variant="outline">
            需要：{ROLE_LABELS[role]}
          </Badge>
        ))}
      </div>
      <div className="mt-5 flex flex-wrap justify-center gap-2">
        <Button asChild variant="primary">
          <Link to={ROLE_HOME[actual]}>回到我的工作台</Link>
        </Button>
        <Button asChild variant="outline">
          <Link to="/login">切换账号</Link>
        </Button>
      </div>
    </Card>
  );
}
