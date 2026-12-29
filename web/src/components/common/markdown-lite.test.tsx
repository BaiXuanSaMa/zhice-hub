import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { MarkdownLite } from "@/components/common/markdown-lite";

const TICK = String.fromCharCode(96);

describe("MarkdownLite（回答渲染，不执行 HTML）", () => {
  it("渲染标题 / 粗体 / 列表", () => {
    render(<MarkdownLite text={"## 结论\n\n本次可记 **1.5 学分**。\n\n- 级别：省级\n- 奖项：二等奖"} />);
    expect(screen.getByText("结论")).toBeInTheDocument();
    expect(screen.getByText("1.5 学分")).toBeInTheDocument();
    expect(screen.getByText("级别：省级")).toBeInTheDocument();
  });

  it("渲染表格与行内代码", () => {
    render(<MarkdownLite text={"| 项目 | 分值 |\n| --- | --- |\n| 省级二等奖 | 2 学分 |\n\n使用 " + TICK + "check_rules.py" + TICK + " 校验。"} />);
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByText("省级二等奖")).toBeInTheDocument();
    expect(screen.getByText("check_rules.py")).toBeInTheDocument();
  });

  it("HTML 原样转义，不执行", () => {
    render(<MarkdownLite text={"<script>alert(1)</script> 安全文本"} />);
    expect(screen.getByText(/安全文本/)).toBeInTheDocument();
  });
});
