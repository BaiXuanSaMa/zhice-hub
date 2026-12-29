import { AnimatePresence, motion } from "motion/react";
import { Bot, CircleSlash, Loader2, LogIn, RotateCcw, Send, Sparkles, Square, UserRound } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { Link } from "react-router-dom";

import { CitationList } from "@/components/common/citation-list";
import { MarkdownLite } from "@/components/common/markdown-lite";
import { VerifyBadge } from "@/components/common/verify-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Textarea } from "@/components/ui/input";
import { useChatStream } from "@/hooks/use-chat-stream";
import { SUGGESTED_QUESTIONS } from "@/lib/chat-copy";
import { USE_MOCK } from "@/lib/api";
import type { Citation, VerifyResult } from "@/lib/types";
import { cn } from "@/lib/utils";

interface ChatEntry {
  id: string;
  question: string;
  answer?: string;
  citations?: Citation[];
  verify?: VerifyResult | null;
  loginRequired?: boolean;
  done?: boolean;
  /** 用户主动停止生成：半截答案保留，但明确标记为未完成并允许重试。 */
  aborted?: boolean;
  /** 本轮确实出错（区别于"用户点停止"）。 */
  failed?: boolean;
  /** 出错文案快照（轮次结束后仍可回看，不依赖当前流状态）。 */
  errorText?: string;
}

/** 输入上限（与后端校验保持一致，防止超长文本被拒后才报错）。 */
const MAX_QUESTION_LENGTH = 8000;

export interface ChatPanelProps {
  /** 未登录匿名模式（CR-08：仅制度/流程类意图可用）。 */
  anonymous?: boolean;
  /** 建议问题；缺省按匿名/登录给默认。 */
  suggestions?: string[];
  title?: string;
  description?: string;
  className?: string;
}

/**
 * 智能问答面板（真实 POST /api/chat/stream，SSE；CR-07/CR-08）。
 * error 事件按 CR-07 终止本次流；匿名个人数据意图会返回"需要登录"提示（200，不是 401）。
 */
export function ChatPanel({
  anonymous = false,
  suggestions,
  title = "智能问答",
  description = "问制度、算学分、查流程；回答带条款出处，数字由规则引擎复算。",
  className,
}: ChatPanelProps) {
  // 多轮会话续接：后端在 meta 事件里下发 session_id，后续提问必须带上它，
  // 否则每问一句都会新建一个会话（历史全丢）。
  const sessionIdRef = useRef<string | null>(null);
  const handleMeta = useCallback((meta: { session_id?: string | null }) => {
    const next = meta.session_id;
    // 匿名模式后端返回空串，保持 null
    sessionIdRef.current = next ? next : null;
  }, []);
  const stream = useChatStream({ anonymous, onMeta: handleMeta });
  const [input, setInput] = useState("");
  const [entries, setEntries] = useState<ChatEntry[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const seqRef = useRef(0);
  const busy = stream.status === "connecting" || stream.status === "streaming";
  const chips = suggestions ?? (anonymous ? SUGGESTED_QUESTIONS.anonymous! : SUGGESTED_QUESTIONS.sutuo_calc!);

  const send = async (text: string) => {
    const question = text.trim();
    if (!question || busy) return;
    seqRef.current += 1;
    const id = `turn-${seqRef.current}`;
    setEntries((previous) => [...previous, { id, question }]);
    setActiveId(id);
    setInput("");
    // 匿名不带 session_id；登录后沿用第一次 meta 下发的 session_id
    await stream.send(question, { sessionId: anonymous ? null : sessionIdRef.current });
  };

  useEffect(() => {
    // done = 正常收尾；aborted = 用户点了停止；error 由渲染层的错误块处理。
    // 三者都要把当前轮快照进 entries，否则答完的内容不会固化。
    if (!activeId) return;
    if (stream.status !== "done" && stream.status !== "aborted" && stream.status !== "error") return;
    const loginRequired = stream.meta?.intent === "auth_required" || stream.meta?.intent_label === "需要登录";
    const settled = stream.status;
    setEntries((previous) =>
      previous.map((entry) =>
        entry.id === activeId
          ? {
              ...entry,
              answer: stream.answer,
              citations: stream.citations,
              verify: stream.verify,
              loginRequired,
              done: true,
              aborted: settled === "aborted",
              failed: settled === "error",
              errorText: settled === "error" ? stream.error ?? "" : undefined,
            }
          : entry,
      ),
    );
  }, [
    stream.status,
    activeId,
    stream.answer,
    stream.citations,
    stream.verify,
    stream.meta,
    stream.error,
  ]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [entries.length, stream.answer, stream.status]);

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void send(input);
    }
  };

  const retry = () => {
    const lastQuestion = [...entries].reverse().find((entry) => entry.question)?.question;
    if (lastQuestion) void send(lastQuestion);
  };

  return (
    <Card className={cn("flex h-full min-h-[420px] flex-col overflow-hidden", className)}>
      <CardHeader className="flex-row items-start justify-between gap-3 border-b border-line/70 pb-3">
        <div>
          <h2 className="font-serif text-base font-semibold text-ink">{title}</h2>
          <p className="mt-0.5 text-xs leading-relaxed text-muted">{description}</p>
        </div>
        <div className="flex flex-col items-end gap-1">
          <Badge variant={anonymous ? "warn" : "outline"} className="hidden sm:inline-flex">
            <Sparkles className="size-3 text-amber" />
            {anonymous ? "匿名 · 制度类问题" : stream.meta?.intent_label ?? "意图路由"}
          </Badge>
          {anonymous ? (
            <Link to="/login" className="text-[10px] text-teal underline-offset-2 hover:underline">
              登录后看个人数据 →
            </Link>
          ) : null}
        </div>
      </CardHeader>

      <CardContent className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-4 pt-4">
        {entries.length === 0 ? (
          <div className="flex flex-1 flex-col items-center justify-center gap-3 py-6 text-center">
            <span className="flex size-11 items-center justify-center rounded-2xl bg-teal-soft text-teal">
              <Bot className="size-5" />
            </span>
            <div>
              <p className="font-serif text-sm font-semibold text-ink">试试这样问</p>
              <p className="mt-1 text-xs text-muted">
                {anonymous
                  ? "未登录也可问制度与办事流程；个人学分数据需登录后查询。"
                  : "答案会标注制度出处，个人数据以登录身份为准。"}
              </p>
            </div>
            <div className="flex flex-wrap justify-center gap-1.5">
              {chips.map((suggestion) => (
                <button
                  key={suggestion}
                  type="button"
                  onClick={() => void send(suggestion)}
                  className="rounded-pill border border-line bg-surface-2/60 px-2.5 py-1 text-xs text-ink-soft transition-colors hover:border-teal/40 hover:bg-teal-soft hover:text-teal"
                >
                  {suggestion}
                </button>
              ))}
            </div>
            {USE_MOCK ? (
              <p className="text-[10px] text-muted/80">当前为离线示例。</p>
            ) : null}
          </div>
        ) : null}

        {entries.map((entry) => {
          const isActive = entry.id === activeId;
          const live = isActive && !entry.done;
          const answer = entry.done ? entry.answer : isActive ? stream.answer : "";
          const citations = entry.done ? entry.citations ?? [] : isActive ? stream.citations : [];
          const verify = entry.done ? entry.verify ?? null : isActive ? stream.verify : null;
          const loginRequired = entry.done ? entry.loginRequired : false;
          // 结束态一律以 entry 快照为准：用户可能已经发了下一句（isActive 变了）
          const aborted = entry.done ? Boolean(entry.aborted) : false;
          const failed = entry.done ? Boolean(entry.failed) : isActive && stream.status === "error";
          const errorText = entry.done ? entry.errorText : isActive ? stream.error : null;
          const requestId = isActive ? stream.requestId : null;
          return (
            <div key={entry.id} className="space-y-2.5">
              <div className="flex items-start justify-end gap-2">
                <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-brand px-3.5 py-2 text-sm leading-relaxed text-white">
                  {entry.question}
                </div>
                <span className="mt-1 flex size-6 shrink-0 items-center justify-center rounded-full bg-surface-2 text-muted">
                  <UserRound className="size-3.5" />
                </span>
              </div>

              <div className="flex items-start gap-2">
                <span className="mt-1 flex size-6 shrink-0 items-center justify-center rounded-full bg-teal-soft text-teal">
                  <Bot className="size-3.5" />
                </span>
                <div className="min-w-0 flex-1 rounded-2xl rounded-bl-sm border border-line bg-surface-2/45 px-3.5 py-2.5">
                  {live && stream.status === "connecting" ? (
                    <p className="flex items-center gap-2 text-xs text-muted">
                      <Loader2 className="size-3.5 animate-spin" />
                      正在检索制度条款并规划工具调用…
                    </p>
                  ) : null}

                  {answer ? (
                    <div className="relative">
                      <MarkdownLite text={answer} />
                      {live && stream.status === "streaming" ? (
                        <span className="ml-0.5 inline-block h-3.5 w-1.5 translate-y-0.5 animate-caret rounded-sm bg-teal" aria-hidden="true" />
                      ) : null}
                    </div>
                  ) : null}

                  {failed ? (
                    <div className="mt-2 rounded-lg border border-danger/25 bg-danger-soft px-2.5 py-2 text-xs text-danger">
                      <p className="font-medium">本次回答未能完成</p>
                      <p className="mt-0.5 leading-relaxed">{errorText ?? "服务端返回了错误事件，请重试。"}</p>
                      <Button
                        variant="outline"
                        size="sm"
                        className="mt-2"
                        onClick={retry}
                        disabled={busy}
                      >
                        <RotateCcw className="size-3.5" />
                        重试
                      </Button>
                    </div>
                  ) : null}

                  {aborted ? (
                    <div className="mt-2 rounded-lg border border-amber/30 bg-amber-soft/50 px-2.5 py-2 text-xs text-amber">
                      <p className="flex items-center gap-1.5 font-medium">
                        <CircleSlash className="size-3.5" />
                        已停止生成
                      </p>
                      <p className="mt-0.5 leading-relaxed">
                        以上为中断前的部分回答，可能不完整；可重试以获取完整答案。
                      </p>
                      <Button
                        variant="outline"
                        size="sm"
                        className="mt-2"
                        onClick={retry}
                        disabled={busy}
                      >
                        <RotateCcw className="size-3.5" />
                        重新生成
                      </Button>
                    </div>
                  ) : null}

                  {loginRequired ? (
                    <div className="mt-2 flex flex-wrap items-center gap-2 rounded-lg border border-amber/25 bg-amber-soft/60 px-2.5 py-2 text-xs text-amber">
                      个人数据类问题需要登录。
                      <Button asChild size="sm" variant="outline">
                        <Link to="/login">
                          <LogIn className="size-3.5" />
                          去登录
                        </Link>
                      </Button>
                    </div>
                  ) : null}

                  {!live || entry.done ? (
                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      {verify ? <VerifyBadge verify={verify} /> : null}
                      {requestId ? (
                        <Badge variant="neutral" className="font-mono text-[10px]">
                          {requestId}
                        </Badge>
                      ) : null}
                      {isActive && stream.usedLlm ? <Badge variant="teal" className="text-[10px]">LLM 增强作答</Badge> : null}
                    </div>
                  ) : null}

                  {citations.length > 0 ? <CitationList citations={citations} className="mt-2" /> : null}

                  {isActive && (stream.trace.length > 0 || stream.suggested.length > 0) ? (
                    <details className="mt-2 rounded-lg border border-line/70 bg-surface/50 px-2.5 py-2 text-xs">
                      <summary className="cursor-pointer select-none text-muted transition-colors hover:text-ink">
                        查看推理轨迹与追问建议（{stream.trace.length} 步）
                      </summary>
                      <ol className="mt-2 space-y-1.5">
                        {stream.trace.map((step, index) => (
                          <li key={`${step.node}-${index}`} className="flex gap-2 text-[11px] leading-relaxed text-muted">
                            <span className="mt-0.5 shrink-0 rounded bg-surface-2 px-1.5 py-0.5 font-mono text-[10px] text-ink-soft">
                              {step.node}
                            </span>
                            <span>{step.detail}</span>
                          </li>
                        ))}
                      </ol>
                      {stream.suggested.length > 0 ? (
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {stream.suggested.map((suggestion) => (
                            <button
                              key={suggestion}
                              type="button"
                              onClick={() => void send(suggestion)}
                              disabled={busy}
                              className="rounded-pill border border-line bg-surface px-2 py-0.5 text-[11px] text-ink-soft transition-colors hover:border-teal/40 hover:text-teal disabled:opacity-50"
                            >
                              {suggestion}
                            </button>
                          ))}
                        </div>
                      ) : null}
                    </details>
                  ) : null}
                </div>
              </div>
            </div>
          );
        })}

        <div ref={bottomRef} />
      </CardContent>

      <div className="border-t border-line/70 bg-surface p-3">
        <div className="flex items-end gap-2">
          <Textarea
            value={input}
            onChange={(event) => setInput(event.target.value)}
            onKeyDown={handleKeyDown}
            rows={2}
            maxLength={MAX_QUESTION_LENGTH}
            placeholder="例如：省级竞赛二等奖加几分？Enter 发送，Shift+Enter 换行"
            aria-label="输入问题"
            className="min-h-[60px] resize-none"
            disabled={busy}
          />
          {busy ? (
            <Button variant="outline" size="icon" onClick={stream.stop} aria-label="停止生成">
              <Square className="size-4" />
            </Button>
          ) : (
            <Button variant="teal" size="icon" onClick={() => void send(input)} disabled={!input.trim()} aria-label="发送问题">
              <Send className="size-4" />
            </Button>
          )}
        </div>
        <p className="mt-1.5 flex flex-wrap items-center gap-x-2 text-[10px] text-muted/80">
          <span>答案由规则引擎 + 检索生成，重要决定请以学院最终认定为准。</span>
          <span className="tabular" aria-live="polite">
            {input.length}/{MAX_QUESTION_LENGTH}
          </span>
          <AnimatePresence>
            {stream.status === "done" && stream.reflect ? (
              <motion.span initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="text-ok">
                反思校验通过
              </motion.span>
            ) : null}
          </AnimatePresence>
        </p>
      </div>
    </Card>
  );
}
