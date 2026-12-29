import { AnimatePresence, motion } from "motion/react";
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from "lucide-react";
import { createContext, useCallback, useContext, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export type ToastVariant = "info" | "success" | "warning" | "error";

export interface ToastInput {
  title: string;
  description?: string;
  variant?: ToastVariant;
  duration?: number;
  /** 后端 request_id：报障凭据，展示在描述下方。 */
  requestId?: string | null;
  /** 后端 detail 文本（problems / warnings），已格式化好的多行字符串。 */
  detail?: string | null;
}

interface ToastItem extends ToastInput {
  id: number;
}

interface ToastContextValue {
  toast: (input: ToastInput) => void;
  dismiss: (id: number) => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

const VARIANT_STYLE: Record<ToastVariant, string> = {
  info: "border-line bg-surface",
  success: "border-ok/30 bg-ok-soft",
  warning: "border-amber/35 bg-amber-soft",
  error: "border-danger/30 bg-danger-soft",
};

const VARIANT_ICON = {
  info: <Info className="size-4 text-teal" />,
  success: <CheckCircle2 className="size-4 text-ok" />,
  warning: <AlertTriangle className="size-4 text-amber" />,
  error: <XCircle className="size-4 text-danger" />,
} as const;

/** 轻量 toast（错误提示用；契约 §6 要求错误 toast）。 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const idRef = useRef(0);

  const dismiss = useCallback((id: number) => {
    setItems((previous) => previous.filter((item) => item.id !== id));
  }, []);

  const toast = useCallback(
    (input: ToastInput) => {
      idRef.current += 1;
      const item: ToastItem = { id: idRef.current, duration: 4200, ...input };
      setItems((previous) => [...previous.slice(-3), item]);
      if (typeof window !== "undefined") {
        window.setTimeout(() => dismiss(item.id), item.duration);
      }
    },
    [dismiss],
  );

  const value = useMemo(() => ({ toast, dismiss }), [toast, dismiss]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div
        aria-live="polite"
        aria-atomic="false"
        className="pointer-events-none fixed bottom-4 right-4 z-[70] flex w-[min(92vw,22rem)] flex-col gap-2"
      >
        <AnimatePresence initial={false}>
          {items.map((item) => {
            const variant = item.variant ?? "info";
            return (
              <motion.div
                key={item.id}
                layout
                initial={{ opacity: 0, y: 12, scale: 0.98 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, x: 16, scale: 0.98 }}
                transition={{ duration: 0.2, ease: "easeOut" }}
                className={cn(
                  "pointer-events-auto flex items-start gap-2.5 rounded-card border p-3 shadow-lift",
                  VARIANT_STYLE[variant],
                )}
              >
                <div className="mt-0.5">{VARIANT_ICON[variant]}</div>
                <div className="flex-1">
                  <p className="text-sm font-medium text-ink">{item.title}</p>
                  {item.description ? (
                    <p className="mt-0.5 text-xs leading-relaxed text-ink-soft/85">{item.description}</p>
                  ) : null}
                  {item.detail ? (
                    <p className="mt-1 whitespace-pre-wrap text-[11px] leading-relaxed text-ink-soft/75">
                      {item.detail}
                    </p>
                  ) : null}
                  {item.requestId ? (
                    <p className="mt-1 font-mono text-[10px] text-muted select-all">request_id {item.requestId}</p>
                  ) : null}
                </div>
                <button
                  type="button"
                  aria-label="关闭提示"
                  onClick={() => dismiss(item.id)}
                  className="rounded p-1 text-muted transition-colors hover:bg-surface-2 hover:text-ink"
                >
                  <X className="size-3.5" />
                </button>
              </motion.div>
            );
          })}
        </AnimatePresence>
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  const context = useContext(ToastContext);
  if (!context) throw new Error("useToast 必须在 ToastProvider 内使用");
  return context;
}
