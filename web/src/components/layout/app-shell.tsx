import { useEffect, useState } from "react";
import { useLocation, useOutlet } from "react-router-dom";

import { PageTransition } from "@/components/motion/page-transition";
import { routeMeta } from "@/components/layout/nav-config";
import { SidebarContent } from "@/components/layout/sidebar";
import { Topbar } from "@/components/layout/topbar";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

const COLLAPSE_KEY = "sutuo-sidebar-collapsed";

function readCollapsed(): boolean {
  try {
    return localStorage.getItem(COLLAPSE_KEY) === "1";
  } catch {
    return false;
  }
}

/** 应用主壳：桌面侧栏 + 顶栏 + 路由内容区（移动端侧栏改抽屉）。 */
export function AppShell() {
  const outlet = useOutlet();
  const location = useLocation();
  const [collapsed, setCollapsed] = useState<boolean>(readCollapsed);
  const [mobileOpen, setMobileOpen] = useState(false);

  useEffect(() => {
    document.title = `${routeMeta(location.pathname).title} · 智策中枢`;
  }, [location.pathname]);

  useEffect(() => {
    try {
      localStorage.setItem(COLLAPSE_KEY, collapsed ? "1" : "0");
    } catch {
      /* noop */
    }
  }, [collapsed]);

  return (
    <div className="min-h-dvh bg-bg">
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-40 hidden border-r border-line/70 bg-bg-subtle/70 lg:block",
          collapsed ? "w-[72px]" : "w-64",
        )}
      >
        <SidebarContent collapsed={collapsed} />
      </aside>

      <div className={cn("flex min-h-dvh flex-col transition-[padding] duration-300", collapsed ? "lg:pl-[72px]" : "lg:pl-64")}>
        <Topbar
          collapsed={collapsed}
          onOpenNav={() => setMobileOpen(true)}
          onToggleCollapsed={() => setCollapsed((value) => !value)}
        />
        <main className="mx-auto w-full max-w-6xl flex-1 px-3 py-5 sm:px-5 lg:px-8 lg:py-8">
          <PageTransition>
            <div key={location.pathname}>{outlet}</div>
          </PageTransition>
        </main>
        <footer className="mx-auto flex w-full max-w-6xl flex-wrap items-center justify-between gap-2 px-4 pb-8 text-[11px] text-muted/80">
          <span>智策中枢 · 开源预览版</span>
          <span>制度有出处 · 分数按规则算 · 个人数据登录可见</span>
        </footer>
      </div>

      <Dialog open={mobileOpen} onOpenChange={setMobileOpen}>
        <DialogContent className="left-0 top-0 h-dvh max-h-dvh w-[86vw] max-w-xs translate-x-0 translate-y-0 rounded-none rounded-r-card border-y-0 border-l-0 p-0">
          <DialogTitle className="sr-only">导航菜单</DialogTitle>
          <SidebarContent onNavigate={() => setMobileOpen(false)} />
        </DialogContent>
      </Dialog>
    </div>
  );
}
