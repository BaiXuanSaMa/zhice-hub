/**
 * 演示账号开关（R-D2 P2：生产 bundle 不内置 demo 凭据）。
 *
 * `__DEMO_ACCOUNTS_ENABLED__` 由 vite.config.ts 在构建期折叠：
 * - 生产默认构建 = false → 下面的 dynamic import 被 Rollup 消除，lib/demo-accounts.ts 不产出；
 * - DEV（vite dev）/ mode=test / VITE_USE_MOCK=1 / VITE_DEMO_ACCOUNTS=1 → true，动态加载演示账号；
 * - 生产如需离线演示（E2）：构建时显式 VITE_DEMO_ACCOUNTS=1（可配合 VITE_DEMO_PASSWORD 注入口令）。
 */
import type { Role } from "./types";

export interface DemoAccount {
  role: Role;
  username: string;
  password: string;
  note: string;
}

/** 是否允许展示/加载演示账号（构建期常量）。 */
export const DEMO_ACCOUNTS_ENABLED: boolean = __DEMO_ACCOUNTS_ENABLED__;

/** 演示口令提示：生产默认构建为空字符串（不出现 demo123 明文）。 */
export const DEMO_PASSWORD: string = DEMO_ACCOUNTS_ENABLED
  ? import.meta.env.VITE_DEMO_PASSWORD || "demo123"
  : "";

/** 动态加载演示账号（未启用时返回空数组，且该分支在生产构建中被消除）。 */
export async function loadDemoAccounts(): Promise<DemoAccount[]> {
  if (!__DEMO_ACCOUNTS_ENABLED__) return [];
  const module = await import("./demo-accounts");
  return module.DEMO_ACCOUNTS;
}
