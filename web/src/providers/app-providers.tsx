import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import type { ReactNode } from "react";

import { TooltipProvider } from "@/components/ui/tooltip";
import { AuthProvider } from "@/providers/auth-provider";
import { ThemeProvider } from "@/providers/theme-provider";
import { ToastProvider } from "@/providers/toast-provider";

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: 1,
        staleTime: 30_000,
        // 个人数据（成绩/素拓/工作量）不能长留内存：离开页面 60s 即回收，
        // 配合 AuthProvider 在登录态变化时 cancelQueries + clear()，避免共享终端串号。
        gcTime: 60_000,
        refetchOnWindowFocus: false,
      },
    },
  });
}

/** 全局 Provider 组合：Query / 主题 / 鉴权 / Toast / Tooltip。 */
export function AppProviders({ children }: { children: ReactNode }) {
  const [queryClient] = useState(createQueryClient);
  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider>
        <AuthProvider>
          <ToastProvider>
            <TooltipProvider delayDuration={220}>{children}</TooltipProvider>
          </ToastProvider>
        </AuthProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}
