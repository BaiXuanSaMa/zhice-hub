import { LogOut, Menu, PanelLeftClose, PanelLeftOpen, ShieldCheck, UserRound } from "lucide-react";
import { useLocation, useNavigate } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { ThemeToggle } from "@/components/layout/theme-toggle";
import { routeMeta } from "@/components/layout/nav-config";
import { ROLE_HOME, ROLE_LABELS } from "@/lib/labels";
import { USE_MOCK } from "@/lib/api";
import { useAuth } from "@/providers/auth-provider";
import { useToast } from "@/providers/toast-provider";

interface TopbarProps {
  collapsed: boolean;
  onOpenNav: () => void;
  onToggleCollapsed: () => void;
}

export function Topbar({ collapsed, onOpenNav, onToggleCollapsed }: TopbarProps) {
  const navigate = useNavigate();
  const { toast } = useToast();
  const { user, logout } = useAuth();
  const location = useLocation();
  const meta = routeMeta(location.pathname);

  const handleLogout = async () => {
    await logout();
    toast({ title: "已退出登录", description: "会话已清除，可切换账号或匿名问制度。", variant: "info" });
    navigate("/login");
  };

  return (
    <header className="sticky top-0 z-30 border-b border-line/70 glass">
      <div className="flex h-14 items-center gap-2 px-3 lg:px-6">
        <Button variant="ghost" size="icon-sm" className="lg:hidden" onClick={onOpenNav} aria-label="打开导航菜单">
          <Menu className="size-4" />
        </Button>
        <Button
          variant="ghost"
          size="icon-sm"
          className="hidden lg:inline-flex"
          onClick={onToggleCollapsed}
          aria-label={collapsed ? "展开侧栏" : "收起侧栏"}
        >
          {collapsed ? <PanelLeftOpen className="size-4" /> : <PanelLeftClose className="size-4" />}
        </Button>

        <nav aria-label="面包屑" className="min-w-0 flex-1">
          <ol className="flex items-center gap-1.5 text-xs text-muted">
            <li className="hidden sm:block">{meta.group}</li>
            <li className="hidden text-line-strong sm:block">/</li>
            <li className="truncate font-medium text-ink">{meta.title}</li>
          </ol>
        </nav>

        <div className="flex items-center gap-1.5">
          {USE_MOCK ? (
            <Badge variant="warn" className="hidden sm:inline-flex">
              离线示例
            </Badge>
          ) : (
            <Badge variant="ok" className="hidden sm:inline-flex">
              真实 API
            </Badge>
          )}
          <ThemeToggle />

          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="sm" className="gap-2 px-1.5" aria-label="账号菜单">
                <span className="flex size-7 items-center justify-center rounded-full bg-brand text-xs font-semibold text-white">
                  {user?.display_name?.slice(0, 1) ?? <UserRound className="size-3.5" />}
                </span>
                <span className="hidden max-w-24 truncate text-xs font-medium text-ink sm:block">
                  {user?.display_name ?? "未登录"}
                </span>
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="min-w-60">
              <DropdownMenuLabel>
                <span className="block text-xs text-ink">
                  {user?.display_name ?? "未登录"}
                  {user ? (
                    <Badge variant="info" className="ml-1.5 scale-90">
                      {ROLE_LABELS[user.role]}
                    </Badge>
                  ) : null}
                </span>
                <span className="mt-0.5 block text-[10px] font-normal text-muted">
                  {user ? `${user.college ?? "全校"} · 数据范围：${user.scope}` : "当前无会话"}
                </span>
              </DropdownMenuLabel>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => navigate(user ? ROLE_HOME[user.role] : "/login")}>
                <ShieldCheck className="size-4 text-muted" />
                我的工作台
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={handleLogout}>
                <LogOut className="size-4 text-muted" />
                退出登录 / 切换账号
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>
    </header>
  );
}
