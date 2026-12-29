import { ArrowLeft, Compass } from "lucide-react";
import { Link } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

export function NotFoundPage() {
  return (
    <div className="flex min-h-dvh items-center justify-center bg-bg px-4">
      <Card className="w-full max-w-lg p-8 text-center">
        <span className="mx-auto flex size-12 items-center justify-center rounded-2xl bg-surface-2 text-ink-soft">
          <Compass className="size-6" />
        </span>
        <p className="mt-4 font-mono text-xs tracking-[0.3em] text-muted">404</p>
        <h1 className="mt-1 font-serif text-2xl font-semibold text-ink">页面不存在</h1>
        <p className="mt-2 text-sm leading-relaxed text-muted">
          该路径不在 v2.0 路由表内。可返回落地页，或直接进入学生 / 教师工作台。
        </p>
        <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
          <Button asChild variant="primary">
            <Link to="/">
              <ArrowLeft className="size-4" />
              返回落地页
            </Link>
          </Button>
          <Button asChild variant="outline">
            <Link to="/student">学生工作台</Link>
          </Button>
          <Button asChild variant="ghost">
            <Link to="/teacher/workload">指导工作量</Link>
          </Button>
        </div>
      </Card>
    </div>
  );
}
