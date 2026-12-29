import { ArrowLeft, ArrowRight, KeyRound, Loader2, LogIn, MessagesSquare, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { ThemeToggle } from "@/components/layout/theme-toggle";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { FieldHint, Input, Label } from "@/components/ui/input";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { USE_MOCK } from "@/lib/api";
import { DEMO_ACCOUNTS_ENABLED, DEMO_PASSWORD, loadDemoAccounts } from "@/lib/demo";
import type { DemoAccount } from "@/lib/demo";
import { errorMessage } from "@/lib/errors";
import { ROLE_HOME, ROLE_LABELS } from "@/lib/labels";
import type { LoginRequest, Role } from "@/lib/types";
import { useAuth } from "@/providers/auth-provider";
import { useToast } from "@/providers/toast-provider";

const ROLES: Role[] = ["student", "teacher", "admin"];

const ROLE_HINT: Record<Role, string> = {
  student: "学号登录：查看个人素拓、学业进度与办事问答",
  teacher: "请用收到的教师测试账号和密码登录，查看制度分值与条款出处。",
  admin: "管理员登录：政策版本管理与评测看板（全校范围）",
};

export function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { user, status, login, logout } = useAuth();
  const { toast } = useToast();
  const [role, setRole] = useState<Role>(import.meta.env.VITE_TEACHER_TRIAL === "1" ? "teacher" : "student");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [demoAccounts, setDemoAccounts] = useState<DemoAccount[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const from = (location.state as { from?: string } | null)?.from;

  // R-D2 P2：演示账号只在 DEV/mock/VITE_DEMO_ACCOUNTS=1 时动态加载；生产 bundle 不含明文账号与 demo123
  // 注意：这里只加载列表用于"点击即登录"，绝不把口令写进 password input——
  // 否则浏览器会把 demo123 提示为已保存密码，甚至自动填充到后续访问。
  useEffect(() => {
    let cancelled = false;
    void loadDemoAccounts().then((accounts) => {
      if (cancelled || accounts.length === 0) return;
      setDemoAccounts(accounts);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const roleAccounts = useMemo(() => demoAccounts.filter((item) => item.role === role), [demoAccounts, role]);

  const switchRole = (next: Role) => {
    setRole(next);
    // 切角色不清空用户已输入的账号密码，避免误清；演示账号改为点击即登录
    setError(null);
  };

  /** 统一登录流程（表单提交与演示账号点击共用）。 */
  const submitLogin = useCallback(
    async (payload: LoginRequest) => {
      setSubmitting(true);
      setError(null);
      try {
        const current = await login(payload);
        toast({
          title: `欢迎回来，${current.display_name}`,
          description: `已以${ROLE_LABELS[current.role]}身份登录（数据范围：${current.scope}）。`,
          variant: "success",
        });
        navigate(from ?? ROLE_HOME[current.role] ?? "/", { replace: true });
        return true;
      } catch (submitError) {
        setError(errorMessage(submitError));
        return false;
      } finally {
        setSubmitting(false);
      }
    },
    [from, login, navigate, toast],
  );

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    await submitLogin({ role, username: username.trim(), password });
  };

  /**
   * 演示账号「点击即登录」：直接调 login()，不往 password input 塞值。
   * 原实现把 demo123 写进受控 input，浏览器会当成用户密码记入密码库并自动填充。
   */
  const loginAsDemo = async (account: DemoAccount) => {
    setRole(account.role);
    setUsername(account.username);
    await submitLogin({ role: account.role, username: account.username, password: account.password });
  };

  return (
    <div className="min-h-dvh bg-bg lg:grid lg:grid-cols-[1.05fr_1fr]">
      <aside className="relative hidden flex-col justify-between overflow-hidden bg-brand p-10 text-white lg:flex">
        <div className="pointer-events-none absolute inset-0 bg-hero opacity-40" aria-hidden="true" />
        <div className="pointer-events-none absolute -right-20 -top-24 size-72 rounded-full border border-white/10" aria-hidden="true" />
        <div className="pointer-events-none absolute -bottom-24 -left-16 size-80 rounded-full border border-white/10" aria-hidden="true" />

        <div className="relative">
          <Link to="/" className="inline-flex items-center gap-2.5">
            <span className="flex size-10 items-center justify-center rounded-xl bg-white/12 font-serif text-lg font-semibold backdrop-blur">
              智
            </span>
            <span>
              <span className="block font-serif text-lg font-semibold leading-tight">智策中枢</span>
              <span className="block text-[10px] tracking-[0.2em] text-white/70">开源预览版</span>
            </span>
          </Link>
          <h1 className="mt-14 max-w-md font-serif text-3xl font-semibold leading-snug">
            制度有出处，
            <br />
            分数按规则算。
          </h1>
          <p className="mt-3 max-w-sm text-sm leading-relaxed text-white/75">
            教师登录后可按成果类别、级别和获奖档次查看合成示例分值。
          </p>
          <ul className="mt-8 space-y-2.5 text-sm text-white/85">
            {[
              "查看对应表号和条款，逐项核对分值",
              "例如，查询高级别学科竞赛省级第一顺位奖",
              "试用结果仅作参考，以学校最终认定为准",
            ].map((item) => (
              <li key={item} className="flex items-center gap-2">
                <ShieldCheck className="size-4 shrink-0 text-teal" />
                {item}
              </li>
            ))}
          </ul>
          <div className="mt-8 rounded-xl border border-white/15 bg-white/5 p-4">
            <p className="flex items-center gap-2 text-xs font-medium text-white/90">
              <MessagesSquare className="size-4 text-amber" />
              不登录，先问制度
            </p>
            <p className="mt-1 text-[11px] leading-relaxed text-white/65">
              匿名仅开放制度/流程类问答，个人学分数据需登录后查询。
            </p>
            <Button asChild size="sm" variant="outline" className="mt-2 border-white/30 bg-transparent text-white hover:bg-white/10">
              <Link to="/#ask-policy">
                去匿名问答
                <ArrowRight className="size-3.5" />
              </Link>
            </Button>
          </div>
        </div>

        <div className="relative flex items-center justify-between text-[11px] text-white/60">
          <span>合成示例数据</span>
          <span>平台演示</span>
        </div>
      </aside>

      <main className="flex min-h-dvh flex-col">
        <div className="flex items-center justify-between px-4 py-4 sm:px-8">
          <Button asChild variant="ghost" size="sm">
            <Link to="/">
              <ArrowLeft className="size-3.5" />
              返回落地页
            </Link>
          </Button>
          <ThemeToggle />
        </div>

        <div className="flex flex-1 items-center justify-center px-4 pb-12 sm:px-8">
          {status === "authenticated" && user ? (
            <Card className="w-full max-w-md p-6 shadow-lift sm:p-8">
              <Badge variant="ok">已登录</Badge>
              <h2 className="mt-3 font-serif text-xl font-semibold text-ink">
                当前账号：{user.display_name}
              </h2>
              <p className="mt-1 text-sm text-muted">
                {ROLE_LABELS[user.role]} · {user.college ?? "全校"} · 数据范围 {user.scope}
              </p>
              <div className="mt-5 flex flex-wrap gap-2">
                <Button variant="teal" onClick={() => navigate(ROLE_HOME[user.role])}>
                  <LogIn className="size-4" />
                  进入我的工作台
                </Button>
                <Button
                  variant="outline"
                  onClick={async () => {
                    await logout();
                    toast({ title: "已退出登录", variant: "info" });
                  }}
                >
                  退出并切换账号
                </Button>
              </div>
              <div className="mt-4 border-t border-line/70 pt-3 text-xs text-muted">
                未登录问答入口：
                <Link to="/#ask-policy" className="text-teal underline-offset-2 hover:underline">
                  先问制度（匿名）
                </Link>
              </div>
            </Card>
          ) : (
            <Card className="w-full max-w-md p-6 shadow-lift sm:p-8">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h2 className="font-serif text-xl font-semibold text-ink">登录智策中枢</h2>
                  <p className="mt-1 text-sm text-muted">{ROLE_HINT[role]}</p>
                </div>
                {USE_MOCK ? <Badge variant="warn">离线示例</Badge> : <Badge variant="ok">平台演示</Badge>}
              </div>

              <Tabs value={role} onValueChange={(value) => switchRole(value as Role)} className="mt-5">
                <TabsList className="w-full justify-between">
                  {ROLES.map((item) => (
                    <TabsTrigger key={item} value={item} className="flex-1 justify-center">
                      {ROLE_LABELS[item]}
                    </TabsTrigger>
                  ))}
                </TabsList>
              </Tabs>

              <form className="mt-5 space-y-4" onSubmit={handleSubmit} autoComplete="off">
                <div className="space-y-1.5">
                  <Label htmlFor="username">试用账号</Label>
                  <Input
                    id="username"
                    name="username"
                    autoComplete="username"
                    value={username}
                    onChange={(event) => setUsername(event.target.value)}
                    placeholder="请输入账号"
                    aria-invalid={Boolean(error)}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="password">密码</Label>
                  <Input
                    id="password"
                    name="password"
                    type="password"
                    autoComplete="current-password"
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    placeholder={DEMO_PASSWORD ? `演示密码 ${DEMO_PASSWORD}` : "请输入密码"}
                  />
                </div>

                {error ? (
                  <p className="rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-xs text-danger" role="alert">
                    {error}
                  </p>
                ) : null}

                <Button type="submit" variant="teal" size="lg" className="w-full" disabled={submitting}>
                  {submitting ? <Loader2 className="size-4 animate-spin" /> : <KeyRound className="size-4" />}
                  {submitting ? "正在登录…" : `以${ROLE_LABELS[role]}身份登录`}
                </Button>
              </form>

              {DEMO_ACCOUNTS_ENABLED && roleAccounts.length > 0 ? (
                <div className="mt-5 rounded-lg border border-line/80 bg-surface-2/50 p-3">
                  <p className="text-xs font-medium text-ink-soft">
                    离线演示账号{DEMO_PASSWORD ? `（密码 ${DEMO_PASSWORD}）` : ""}
                  </p>
                  <ul className="mt-1.5 space-y-1">
                    {roleAccounts.map((item) => (
                      <li key={item.username}>
                        <button
                          type="button"
                          onClick={() => void loginAsDemo(item)}
                          disabled={submitting}
                          className="flex w-full items-center justify-between gap-2 rounded px-1 py-0.5 text-left text-[11px] text-muted transition-colors hover:bg-surface hover:text-teal disabled:opacity-50"
                          title="点击直接以该演示账号登录"
                        >
                          <span className="font-mono">{item.username}</span>
                          <span className="truncate">{item.note}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                  <FieldHint className="mt-2">
                    点击账号可直接登录（口令不会填入密码框，避免被浏览器记入密码库）。账号由服务端 seed
                    生成；生产构建不内置演示账号与口令（仅 DEV / mock / VITE_DEMO_ACCOUNTS=1 时加载）。
                  </FieldHint>
                </div>
              ) : (
                <div className="mt-5 rounded-lg border border-line/80 bg-surface-2/50 p-3">
                  <p className="text-xs font-medium text-ink-soft">试用账号说明</p>
                  <FieldHint className="mt-1">
                    请使用平台试用账号。尚未接入统一认证，请勿输入学校密码。
                  </FieldHint>
                </div>
              )}

              <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-line/70 pt-3 text-xs text-muted">
                <Link to="/#ask-policy" className="text-teal underline-offset-2 hover:underline">
                  不登录，先问制度 →
                </Link>
                <Link to="/activate" className="text-teal underline">邀请码激活</Link>
              </div>
            </Card>
          )}
        </div>

        <div className="px-4 pb-6 text-center text-[11px] text-muted sm:px-8">
          体验时请使用虚构信息。反馈问题时请注明操作步骤，勿附密码或个人资料。
        </div>
      </main>
    </div>
  );
}
