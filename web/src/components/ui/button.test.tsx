import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Button } from "@/components/ui/button";

describe("Button", () => {
  it("渲染主按钮并响应点击", () => {
    const onClick = vi.fn();
    render(<Button onClick={onClick}>登录</Button>);
    const button = screen.getByRole("button", { name: "登录" });
    expect(button).toHaveClass("bg-brand");
    fireEvent.click(button);
    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it("asChild 渲染为链接（保留语义）", () => {
    render(
      <Button asChild variant="outline">
        <a href="/student">学生端</a>
      </Button>,
    );
    const link = screen.getByRole("link", { name: "学生端" });
    expect(link).toHaveAttribute("href", "/student");
    expect(link).toHaveClass("border-line-strong");
  });

  it("disabled 时不触发点击", () => {
    const onClick = vi.fn();
    render(
      <Button disabled onClick={onClick}>
        提交
      </Button>,
    );
    fireEvent.click(screen.getByRole("button", { name: "提交" }));
    expect(onClick).not.toHaveBeenCalled();
  });
});
