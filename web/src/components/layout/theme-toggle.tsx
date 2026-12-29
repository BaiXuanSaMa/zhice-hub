import { Check, Monitor, Moon, Sun } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useTheme } from "@/providers/theme-provider";
import type { ThemeMode } from "@/providers/theme-provider";

const OPTIONS: { value: ThemeMode; label: string; icon: typeof Sun }[] = [
  { value: "light", label: "浅色", icon: Sun },
  { value: "dark", label: "深色", icon: Moon },
  { value: "system", label: "跟随系统", icon: Monitor },
];

/** 主题切换：浅色 / 深色 / 跟随系统（localStorage 持久化，首帧无闪屏）。 */
export function ThemeToggle() {
  const { mode, resolvedTheme, setMode } = useTheme();

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={resolvedTheme === "dark" ? "主题：深色" : "主题：浅色"}
          title="切换主题"
        >
          {resolvedTheme === "dark" ? <Sun className="size-4" /> : <Moon className="size-4" />}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuLabel>外观</DropdownMenuLabel>
        {OPTIONS.map((option) => {
          const Icon = option.icon;
          return (
            <DropdownMenuCheckboxItem
              key={option.value}
              checked={mode === option.value}
              onSelect={() => setMode(option.value)}
            >
              <Icon className="size-4 text-muted" />
              {option.label}
              {mode === option.value ? <Check className="ml-auto size-3.5 text-teal" /> : null}
            </DropdownMenuCheckboxItem>
          );
        })}
        <DropdownMenuSeparator />
        <p className="max-w-56 px-2.5 pb-1 pt-1 text-[10px] leading-relaxed text-muted">
          已遵守 prefers-reduced-motion；深色模式跟随系统或手动选择。
        </p>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
