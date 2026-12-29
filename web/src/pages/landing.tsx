import {
  ArrowRight,
  BookOpenCheck,
  Calculator,
  ClipboardCheck,
  FileSearch,
  GraduationCap,
  ShieldCheck,
  Sparkles,
  Users,
} from "lucide-react";
import { Link } from "react-router-dom";

import { ChatPanel } from "@/components/chat/chat-panel";
import { ThemeToggle } from "@/components/layout/theme-toggle";
import { Reveal, StaggerGroup, StaggerItem } from "@/components/motion/reveal";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

const NAV_LINKS = [
  { to: "/student", label: "学生端" },
  { to: "/teacher/workload", label: "教师工作台" },
  { to: "/admin/policy", label: "管理端" },
];

const FEATURES = [
  {
    icon: FileSearch,
    title: "查得准",
    description: "制度问题走混合检索 + 重排，答案必须带文件与条款出处；检索不到就明确说没有。",
    tone: "text-teal bg-teal-soft",
  },
  {
    icon: Calculator,
    title: "算得清",
    description: "素拓计分、工作量分配由规则引擎逐条计算，不让模型心算；分配比例、4 项上限、去重全部可核对。",
    tone: "text-amber bg-amber-soft",
  },
  {
    icon: ClipboardCheck,
    title: "审得动",
    description: "教师批量初审带条款依据，一键生成可发给学生的回复话术；指导工作量逐项落到表号与条款。",
    tone: "text-brand bg-brand/10",
  },
];

const ROLES = [
  {
    icon: GraduationCap,
    title: "学生端",
    description: "素拓诊断、毕业体检、办事流程，一个入口问清楚。",
    to: "/student",
    cta: "进入学生工作台",
  },
  {
    icon: Users,
    title: "教师工作台",
    description: "材料初审、进度看板、制度速查与指导工作量统计。",
    to: "/teacher/workload",
    cta: "进入教师工作台",
  },
  {
    icon: BookOpenCheck,
    title: "管理端",
    description: "政策版本管理、条款差异对照、发布回滚与评测看板。",
    to: "/admin/policy",
    cta: "进入政策库",
  },
];

const STATS = [
  { value: "核算", label: "教师工作量", hint: "按成果与分配比例试算" },
  { value: "对照", label: "政策依据", hint: "定位条款和计分表" },
  { value: "查询", label: "学生素拓", hint: "了解认定要求与材料" },
  { value: "汇总", label: "年度统计", hint: "核对计入与排除明细" },
];

export function LandingPage() {
  return (
    <div className="min-h-dvh bg-bg">
      <div className="pointer-events-none absolute inset-x-0 top-0 h-[520px] bg-hero opacity-90" aria-hidden="true" />

      <header className="relative z-10 mx-auto flex w-full max-w-6xl items-center justify-between px-4 py-5 sm:px-6">
        <Link to="/" className="flex items-center gap-2.5">
          <span className="flex size-9 items-center justify-center rounded-xl bg-brand font-serif text-base font-semibold text-white shadow-card">
            素
          </span>
          <span>
            <span className="block font-serif text-base font-semibold leading-tight text-ink">智策中枢</span>
            <span className="block text-[10px] tracking-[0.18em] text-muted">开源预览版</span>
          </span>
        </Link>
        <nav className="hidden items-center gap-5 text-sm text-ink-soft md:flex" aria-label="产品导航">
          {NAV_LINKS.map((link) => (
            <Link key={link.to} to={link.to} className="transition-colors hover:text-teal">
              {link.label}
            </Link>
          ))}
        </nav>
        <div className="flex items-center gap-1.5">
          <ThemeToggle />
          <Button asChild size="sm" variant="primary">
            <Link to="/login">
              进入演示
              <ArrowRight className="size-3.5" />
            </Link>
          </Button>
        </div>
      </header>

      <main className="relative z-10 mx-auto w-full max-w-6xl px-4 pb-16 sm:px-6">
        <section className="grid items-center gap-10 py-12 lg:grid-cols-[1.15fr_0.85fr] lg:py-16">
          <div>
            <Reveal>
              <Badge variant="info" className="gap-1.5">
                <Sparkles className="size-3" />
                离线演示
              </Badge>
            </Reveal>
            <Reveal delay={0.06}>
              <h1 className="mt-4 max-w-2xl font-serif text-[34px] font-semibold leading-[1.18] tracking-tight text-ink sm:text-[46px]">
                智策中枢
                <br />
                <span className="text-teal">教师工作量核算</span>与学生服务
              </h1>
            </Reveal>
            <Reveal delay={0.12}>
              <p className="mt-4 max-w-xl text-pretty text-[15px] leading-relaxed text-ink-soft">
                教师可以按年度查看指导成果，核对分配比例和未计入原因。
                学生可以查询素拓政策、试算学分，了解申报所需材料。
              </p>
            </Reveal>
            <Reveal delay={0.18}>
              <div className="mt-7 flex flex-wrap items-center gap-3">
                <Button asChild size="lg" variant="teal">
                  <Link to="/teacher/workload">
                    查询指导工作量
                    <ArrowRight className="size-4" />
                  </Link>
                </Button>
                <Button asChild size="lg" variant="outline">
                  <a href="#ask-policy">先问制度（免登录）</a>
                </Button>
              </div>
            </Reveal>
            <Reveal delay={0.24}>
              <dl className="mt-9 grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
                {STATS.map((stat) => (
                  <div key={stat.label}>
                    <dt className="text-[11px] text-muted">{stat.label}</dt>
                    <dd className="mt-0.5 font-serif text-2xl font-semibold text-ink">{stat.value}</dd>
                    <dd className="text-[10px] text-muted/80">{stat.hint}</dd>
                  </div>
                ))}
              </dl>
            </Reveal>
          </div>

          <Reveal delay={0.15} className="relative">
            <div className="absolute -inset-6 rounded-[32px] bg-gradient-to-tr from-teal/12 via-transparent to-amber/14 blur-2xl" aria-hidden="true" />
            <Card className="relative overflow-hidden border-line/80 bg-surface/95 p-0 shadow-lift">
              <div className="flex items-center justify-between border-b border-line/70 px-4 py-3">
                <div className="flex items-center gap-1.5">
                  <span className="size-2 rounded-full bg-danger/70" />
                  <span className="size-2 rounded-full bg-amber/70" />
                  <span className="size-2 rounded-full bg-ok/70" />
                </div>
                <span className="text-[10px] tracking-wide text-muted">制度问答示例</span>
              </div>
              <div className="space-y-3 p-4">
                <div className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-sm bg-brand px-3.5 py-2 text-xs leading-relaxed text-white">
                  多人共同指导时，第一指导教师至少分配多少？
                </div>
                <div className="max-w-[92%] rounded-2xl rounded-bl-sm border border-line bg-surface-2/60 px-3.5 py-2.5 text-xs leading-relaxed text-ink-soft">
                  指导教师分配比例按所选规则校验，计算结果保留规则依据。
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    <Badge variant="info" className="scale-90">工作量办法 · 第八条</Badge>
                    <Badge variant="ok" className="scale-90">
                      <ShieldCheck className="size-3" /> 合成工作量规则
                    </Badge>
                  </div>
                </div>
                <div className="flex items-center gap-2 text-[10px] text-muted">
                  <span className="inline-flex size-5 items-center justify-center rounded-full bg-teal-soft text-teal">
                    <ShieldCheck className="size-3" />
                  </span>
                  答案三要素：制度出处 · 规则计算 · 个人数据
                </div>
              </div>
            </Card>
          </Reveal>
        </section>

        <section className="py-6" aria-labelledby="features-title">
          <Reveal>
            <p className="text-[11px] font-semibold tracking-[0.22em] text-teal">能做什么</p>
            <h2 id="features-title" className="mt-1 font-serif text-2xl font-semibold text-ink">
              三件事做扎实：查、算、审
            </h2>
          </Reveal>
          <StaggerGroup className="mt-5 grid gap-4 md:grid-cols-3">
            {FEATURES.map((feature) => {
              const Icon = feature.icon;
              return (
                <StaggerItem key={feature.title}>
                  <Card className="h-full p-5 transition-shadow hover:shadow-lift">
                    <span className={`inline-flex size-9 items-center justify-center rounded-xl ${feature.tone}`}>
                      <Icon className="size-4.5" />
                    </span>
                    <h3 className="mt-3 font-serif text-base font-semibold text-ink">{feature.title}</h3>
                    <p className="mt-1.5 text-sm leading-relaxed text-muted">{feature.description}</p>
                  </Card>
                </StaggerItem>
              );
            })}
          </StaggerGroup>
        </section>

        <section className="py-10" aria-labelledby="roles-title">
          <Reveal>
            <p className="text-[11px] font-semibold tracking-[0.22em] text-teal">按角色进入</p>
            <h2 id="roles-title" className="mt-1 font-serif text-2xl font-semibold text-ink">
              两个入口，一套规则
            </h2>
            <p className="mt-1.5 max-w-2xl text-sm text-muted">
              学生端与教师端共用同一套规则引擎与知识库，口径不会打架；管理端负责政策版本与评测。
            </p>
          </Reveal>
          <StaggerGroup className="mt-5 grid gap-4 md:grid-cols-3" delay={0.05}>
            {ROLES.map((role) => {
              const Icon = role.icon;
              return (
                <StaggerItem key={role.title}>
                  <Link to={role.to} className="group block h-full focus-visible:rounded-card">
                    <Card className="flex h-full flex-col p-5 transition-all group-hover:-translate-y-0.5 group-hover:shadow-lift">
                      <div className="flex items-center justify-between">
                        <span className="inline-flex size-9 items-center justify-center rounded-xl bg-surface-2 text-ink-soft">
                          <Icon className="size-4.5" />
                        </span>
                        <ArrowRight className="size-4 text-muted transition-transform group-hover:translate-x-0.5 group-hover:text-teal" />
                      </div>
                      <h3 className="mt-3 font-serif text-base font-semibold text-ink">{role.title}</h3>
                      <p className="mt-1.5 flex-1 text-sm leading-relaxed text-muted">{role.description}</p>
                      <span className="mt-3 text-xs font-medium text-teal">{role.cta}</span>
                    </Card>
                  </Link>
                </StaggerItem>
              );
            })}
          </StaggerGroup>
        </section>

        <section id="ask-policy" className="scroll-mt-20 py-10" aria-labelledby="ask-policy-title">
          <Reveal>
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <p className="text-[11px] font-semibold tracking-[0.22em] text-teal">先问制度 · 无需登录</p>
                <h2 id="ask-policy-title" className="mt-1 font-serif text-2xl font-semibold text-ink">
                  匿名也能问清制度与流程
                </h2>
                <p className="mt-1.5 max-w-2xl text-sm leading-relaxed text-muted">
                  未登录仅开放制度/流程类问答（素拓规则、计分、新旧对照、办事流程等），个人学分数据请登录后查询；
                  回答同样带条款出处与数字校验。
                </p>
              </div>
              <Badge variant="info">公开咨询 · 请勿填写个人信息</Badge>
            </div>
          </Reveal>
          <Reveal delay={0.06} className="mt-4">
            <ChatPanel
              anonymous
              title="先问制度（匿名）"
              description="不用登录即可问素拓制度与办事流程；问个人数据时会提示登录。"
            />
          </Reveal>
        </section>

        <Reveal className="mt-4">
          <Card className="flex flex-col items-start justify-between gap-4 border-teal/20 bg-teal-soft/50 p-6 sm:flex-row sm:items-center">
            <div>
              <h2 className="font-serif text-lg font-semibold text-ink">进入个人工作台</h2>
              <p className="mt-1 max-w-xl text-sm leading-relaxed text-ink-soft">
                请使用平台试用账号登录。暂未对接学校统一认证，请勿输入学校密码。
              </p>
            </div>
            <Button asChild variant="primary">
              <Link to="/login">
                登录智策中枢
                <ArrowRight className="size-4" />
              </Link>
            </Button>
          </Card>
        </Reveal>
      </main>

      <footer className="relative z-10 border-t border-line/70 py-6">
        <div className="mx-auto flex w-full max-w-6xl flex-col items-center justify-between gap-2 px-4 text-[11px] text-muted sm:flex-row sm:px-6">
          <span>智策中枢 · 示例高校 · 开源预览版</span>
          <span>制度有出处 · 分数按规则算 · 个人数据登录可见</span>
        </div>
      </footer>
    </div>
  );
}