import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import * as api from "@/lib/api";
import type { AuthUser, LoginRequest } from "@/lib/types";

export type AuthStatus = "loading" | "authenticated" | "anonymous";

interface AuthContextValue {
  user: AuthUser | null;
  status: AuthStatus;
  login: (payload: LoginRequest) => Promise<AuthUser>;
  logout: () => Promise<void>;
  clearSession: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [status, setStatus] = useState<AuthStatus>("loading");
  const queryClient = useQueryClient();

  /**
   * 清空 Query 缓存（P0：共享终端会看到上一个账号的成绩）。
   *
   * 成绩、素拓、工作量都是按登录身份返回的个人数据。只要登录态发生变化
   * （登录 / 登出 / 会话失效），必须立刻取消在途请求并清掉整棵缓存树，
   * 否则 gcTime 内下一个账号会先看到上一个账号的数据。
   */
  const resetQueryCache = useCallback(() => {
    void queryClient.cancelQueries();
    queryClient.clear();
  }, [queryClient]);

  const clearSession = useCallback(() => {
    resetQueryCache();
    setUser(null);
    setStatus("anonymous");
  }, [resetQueryCache]);

  useEffect(() => {
    let cancelled = false;
    api
      .fetchMe()
      .then((current) => {
        if (cancelled) return;
        setUser(current);
        setStatus("authenticated");
      })
      .catch(() => {
        if (cancelled) return;
        setUser(null);
        setStatus("anonymous");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // 任意 API 返回 401（会话过期/被清）时由 api.ts 广播，这里统一回未登录态
  useEffect(() => {
    const handler = () => clearSession();
    window.addEventListener(api.UNAUTHORIZED_EVENT, handler);
    return () => window.removeEventListener(api.UNAUTHORIZED_EVENT, handler);
  }, [clearSession]);

  const login = useCallback(
    async (payload: LoginRequest) => {
      const current = await api.login(payload);
      // 换账号前先清掉上一个身份的缓存，再写入新身份（顺序不能反）
      resetQueryCache();
      setUser(current);
      setStatus("authenticated");
      return current;
    },
    [resetQueryCache],
  );

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      /* 会话已失效也视为退出成功 */
    } finally {
      clearSession();
    }
  }, [clearSession]);

  const value = useMemo(
    () => ({ user, status, login, logout, clearSession }),
    [user, status, login, logout, clearSession],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth 必须在 AuthProvider 内使用");
  return context;
}
