import { fileURLToPath, URL } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";

// 前端构建配置：Tailwind v4 走 Vite 插件（无 PostCSS 配置）；开发代理 /api -> 本机 FastAPI（契约 §6）。
//
// R-D2 P2：mock / 演示账号开关在构建期折叠为字面量（define），这样：
// - 生产默认构建（未设置 VITE_USE_MOCK）里 USE_MOCK=false、演示账号 false，
//   mock 与 demo-accounts 动态 chunk 不产出、bundle 不含 demo123；
// - 离线演示构建 VITE_USE_MOCK=1（或 VITE_DEMO_ACCOUNTS=1）才会包含；
// - 单测（mode=test）固定 mock，保证 hermetic。
//
// P0（2026-12 复核）：mock 产物曾能被误部署——任何用户名 + demo123 + 任选角色（含 admin）
// 都能登录。现在从"物理上"堵死，三层互不依赖的保护：
// 1. 构建期直接抛错：非 test 模式设置 VITE_USE_MOCK=1 无法构建（不再产出 mock bundle）；
// 2. 产物目录隔离：万一走测试模式构建，产物也只落在 dist-mock/，deploy/Dockerfile.web 只认 dist/；
// 3. scripts/verify.ps1 构建后断言 dist/assets/*.js 里 0 命中演示凭据。
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const useMock = mode === "test" ? true : env.VITE_USE_MOCK === "1";

  // P0：mock 只允许出现在单测里，禁止任何真实构建产出 mock 包（防止误部署后任意角色可登录）
  if (mode !== "test" && useMock) {
    throw new Error(
      "禁止 mock 构建：VITE_USE_MOCK=1 只能用于本地或 test 模式。" +
        "生产/演示部署必须连真实后端；要离线演示请改用 vite dev（npm run dev）。",
    );
  }

  const demoAccounts = mode !== "production" || useMock || env.VITE_DEMO_ACCOUNTS === "1";

  return {
    plugins: [react(), tailwindcss()],
    define: {
      __USE_MOCK__: JSON.stringify(useMock),
      __DEMO_ACCOUNTS_ENABLED__: JSON.stringify(demoAccounts),
    },
    resolve: {
      alias: {
        "@": fileURLToPath(new URL("./src", import.meta.url)),
      },
    },
    server: {
      host: "127.0.0.1",
      port: 5173,
      proxy: {
        "/api": {
          target: "http://127.0.0.1:8000",
          changeOrigin: true,
        },
      },
    },
    build: {
      // P0：mock 产物只落 dist-mock/（deploy/Dockerfile.web 只认 dist/），
      // 让"误把 mock 包部署上线"在目录层面就不可能发生。
      outDir: useMock ? "dist-mock" : "dist",
      sourcemap: false,
      chunkSizeWarningLimit: 900,
      rollupOptions: {
        output: {
          // ECharts 体积大且只在部分页面出现，单独拆 chunk（D1 先按包拆，D2 可改路由级 lazy）
          manualChunks(id) {
            if (id.includes("node_modules/echarts") || id.includes("node_modules/zrender")) return "echarts";
            if (id.includes("node_modules/motion") || id.includes("node_modules/framer-motion")) return "motion";
            return undefined;
          },
        },
      },
    },
    test: {
      environment: "jsdom",
      setupFiles: ["./src/test/setup.ts"],
      include: ["src/**/*.test.{ts,tsx}"],
      restoreMocks: true,
    },
  };
});
