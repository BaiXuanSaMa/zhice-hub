import { NavLink } from "react-router-dom";

import { APP_VERSION, navGroupsForRole } from "@/components/layout/nav-config";
import { Badge } from "@/components/ui/badge";
import { USE_MOCK } from "@/lib/api";
import { useAuth } from "@/providers/auth-provider";
import { cn } from "@/lib/utils";

interface SidebarContentProps {
  collapsed?: boolean;
  onNavigate?: () => void;
}

/** 品牌块 + 按角色过滤的分组导航（桌面侧栏与移动抽屉复用）。 */
export function SidebarContent({ collapsed = false, onNavigate }: SidebarContentProps) {
  const { user } = useAuth();
  const groups = navGroupsForRole(user?.role ?? null);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className={cn("flex items-center gap-2.5 px-4 pb-3 pt-4", collapsed && "justify-center px-2")}>
        <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-brand font-serif text-base font-semibold text-white shadow-card">
          素
        </span>
        {!collapsed ? (
          <div className="min-w-0">
            <p className="truncate font-serif text-base font-semibold leading-tight text-ink">智策中枢</p>
            <p className="truncate text-[10px] tracking-[0.16em] text-muted">{APP_VERSION}</p>
          </div>
        ) : null}
      </div>

      <nav aria-label="主导航" className="no-scrollbar flex-1 overflow-y-auto px-2 pb-3">
        {groups.map((group) => (
          <div key={group.id} className="mb-2">
            {!collapsed ? (
              <div className="flex items-center justify-between px-3 pb-1 pt-2.5">
                <p className="text-[10px] font-semibold tracking-[0.2em] text-muted/80">{group.label}</p>
                <span className="text-[10px] text-muted/60">{group.hint}</span>
              </div>
            ) : (
              <div className="mx-auto my-2 h-px w-6 bg-line" aria-hidden="true" />
            )}
            <ul className="space-y-0.5">
              {group.items.map((item) => {
                const Icon = item.icon;
                return (
                  <li key={item.to}>
                    <NavLink
                      to={item.to}
                      end={item.to === "/teacher" || item.to === "/student"}
                      onClick={onNavigate}
                      title={collapsed ? item.label : undefined}
                      className={({ isActive }) =>
                        cn(
                          "group relative flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors",
                          "text-ink-soft hover:bg-surface-2 hover:text-ink",
                          collapsed && "justify-center px-2",
                          isActive &&
                            "bg-surface text-ink shadow-card before:absolute before:inset-y-2 before:left-0 before:w-[3px] before:rounded-r before:bg-teal",
                        )
                      }
                    >
                      {({ isActive }) => (
                        <>
                          <Icon
                            className={cn(
                              "size-4 shrink-0 transition-colors",
                              isActive ? "text-teal" : "text-muted group-hover:text-ink-soft",
                            )}
                          />
                          <span className={cn("truncate", collapsed && "sr-only")}>{item.label}</span>
                        </>
                      )}
                    </NavLink>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>

      <div className={cn("border-t border-line/70 px-3 py-3", collapsed && "px-2")}>
        {collapsed ? (
          <div className="flex justify-center">
            <span className="size-2 rounded-full bg-teal" aria-label="mock 模式" />
          </div>
        ) : (
          <div className="rounded-lg border border-line/70 bg-surface/60 p-2.5">
            <p className="text-[11px] font-medium text-ink-soft">
              {USE_MOCK ? "离线示例 数据" : "已连接平台演示"}
            </p>
            <p className="mt-0.5 text-[10px] leading-relaxed text-muted">
              {USE_MOCK ? "VITE_USE_MOCK=1 · 仅离线 fallback" : "VITE_USE_MOCK 未开启"}
            </p>
            {user ? (
              <Badge variant="neutral" className="mt-1.5 text-[10px]">
                {user.display_name} · {user.scope}
              </Badge>
            ) : null}
          </div>
        )}
      </div>
    </div>
  );
}
