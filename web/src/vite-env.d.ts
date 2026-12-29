/// <reference types="vite/client" />

// 构建期常量（vite.config.ts 的 define，R-D2 P2）：生产默认构建会折叠为 false，
// 从而不产出 mock / demo-accounts 动态 chunk，也不含 demo123 明文。
declare const __USE_MOCK__: boolean;
declare const __DEMO_ACCOUNTS_ENABLED__: boolean;

interface ImportMetaEnv {
  readonly VITE_API_BASE?: string;
  readonly VITE_USE_MOCK?: string;
  /** 仅离线演示构建：等于 "1" 时加载 lib/demo-accounts.ts（生产默认不加载）。 */
  readonly VITE_DEMO_ACCOUNTS?: string;
  /** 仅离线演示构建：覆盖演示口令提示（缺省 DEV/mock 下为 demo123）。 */
  readonly VITE_DEMO_PASSWORD?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}