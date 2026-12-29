import { render, screen } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { routes } from "@/app/router";
import { AppProviders } from "@/providers/app-providers";

function renderRoute(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  return render(
    <AppProviders>
      <RouterProvider router={router} />
    </AppProviders>,
  );
}

describe("路由与守卫（契约 §6 + CR-05/06/08）", () => {
  it("落地页可渲染，并包含匿名问答入口（CR-08）", async () => {
    renderRoute("/");
    expect(await screen.findByRole("heading", { name: /智策中枢.*教师工作量核算/ })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "匿名也能问清制度与流程" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "先问制度（匿名）" })).toBeInTheDocument();
  });

  it("试用账号激活不接受自行选择角色", async () => {
    renderRoute("/activate");
    expect(await screen.findByRole("heading", {name: "激活试用账号"})).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  });

  it("登录页可渲染，展示三种角色与演示账号", async () => {
    renderRoute("/login");
    expect(await screen.findByRole("heading", { name: "登录智策中枢" }, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "学生" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "教师" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "管理员" })).toBeInTheDocument();
    expect(await screen.findByText(/9900000003/)).toBeInTheDocument();
  });

  it("未登录访问受保护页面会被引导到登录页", async () => {
    renderRoute("/teacher/workload");
    expect(await screen.findByRole("heading", { name: "登录智策中枢" }, { timeout: 3000 })).toBeInTheDocument();
  });

  it("未知路由回退 404 页面", async () => {
    renderRoute("/not-a-route");
    expect(await screen.findByRole("heading", { name: "页面不存在" })).toBeInTheDocument();
  });
});
