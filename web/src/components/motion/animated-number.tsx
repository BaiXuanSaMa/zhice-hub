import { animate, useInView, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";

import { formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";

interface AnimatedNumberProps {
  value: number;
  digits?: number;
  suffix?: string;
  prefix?: string;
  className?: string;
  duration?: number;
}

/** 数字滚动（契约 §6：数字滚动）；reduced-motion 时直接显示最终值。 */
export function AnimatedNumber({
  value,
  digits,
  suffix = "",
  prefix = "",
  className,
  duration = 1.1,
}: AnimatedNumberProps) {
  const ref = useRef<HTMLSpanElement | null>(null);
  const inView = useInView(ref, { once: true, margin: "-30px" });
  const reduce = useReducedMotion();
  const [display, setDisplay] = useState(reduce ? value : 0);

  useEffect(() => {
    if (reduce) {
      setDisplay(value);
      return;
    }
    if (!inView) return;
    const controls = animate(0, value, {
      duration,
      ease: "easeOut",
      onUpdate: (latest) => setDisplay(latest),
    });
    return () => controls.stop();
  }, [inView, value, duration, reduce]);

  return (
    <span ref={ref} className={cn("tabular", className)}>
      {prefix}
      {formatNumber(display, digits)}
      {suffix}
    </span>
  );
}
