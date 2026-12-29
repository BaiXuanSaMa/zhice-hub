// @vitest-environment node
// 需要一个真实的 Node 环境：vite.config.ts 会加载 esbuild，而 esbuild 在 jsdom 下
// 会因 TextEncoder 的全局不匹配直接抛 Invariant violation。
import { describe, expect, it } from "vitest";

import viteConfig from "@/../vite.config";

/**
 * P0 回归：mock 构建必须在配置层就被拒绝。
 * 事故背景：mock 包里任意用户名 + demo123 + 任选角色（含 admin）都能登录；
 * 一旦被误部署就是整站后门。这里直接调用 vite 的配置函数断言它会抛错。
 */
type ConfigFactory = (env: { mode: string; command: string }) => { build?: { outDir?: string } };

function resolveConfig(mode: string, command = "build") {
  const factory = viteConfig as unknown as ConfigFactory;
  return factory({ mode, command });
}

describe("vite.config：mock 产物物理上不可能被误部署", () => {
  it("生产构建（mode=production，无 VITE_USE_MOCK）不启用 mock，产物落 dist/", () => {
    const config = resolveConfig("production");
    expect(config.build?.outDir).toBe("dist");
  });

  it("非 test 模式设置 VITE_USE_MOCK=1 直接抛错，构建失败", () => {
    const original = process.env.VITE_USE_MOCK;
    process.env.VITE_USE_MOCK = "1";
    try {
      expect(() => resolveConfig("production")).toThrowError(/禁止 mock 构建/);
      expect(() => resolveConfig("development")).toThrowError(/禁止 mock 构建/);
    } finally {
      if (original === undefined) delete process.env.VITE_USE_MOCK;
      else process.env.VITE_USE_MOCK = original;
    }
  });

  it("test 模式产物落 dist-mock/，不会覆盖可部署的 dist/", () => {
    const config = resolveConfig("test", "serve");
    expect(config.build?.outDir).toBe("dist-mock");
  });
});
