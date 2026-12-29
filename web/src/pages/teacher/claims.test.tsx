import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { expect, it, vi } from "vitest";
import { request } from "@/lib/api";
import { ClaimsPage } from "./claims";

vi.mock("@/providers/auth-provider", () => ({ useAuth: () => ({ user: { teacher_id: "first", user_id: "A" } }) }));
vi.mock("@/lib/api", () => ({ request: vi.fn(async () => []) }));

it("第一指导教师可添加成员并提交整数比例", async () => {
  render(<MemoryRouter><QueryClientProvider client={new QueryClient()}><ClaimsPage /></QueryClientProvider></MemoryRouter>);
  await screen.findByText("本年度暂无记录。");
  fireEvent.click(screen.getByText("登记获奖、结题或重点团队立项成果"));
  fireEvent.click(screen.getByText("增加教师"));
  const change = (node: HTMLElement, value: string) => fireEvent.change(node, {target: {value}});
  change(screen.getByLabelText("成果名称"), "合成项目");
  change(screen.getByLabelText("作品编号"), "A-1");
  change(screen.getByLabelText("获奖或结题日期"), "2025-01-01");
  change(screen.getByLabelText("第 2 位教师编号"), "second");
  const shares = screen.getAllByRole("spinbutton");
  change(shares[0], "60");
  change(shares[1], "40");
  fireEvent.click(screen.getByText("确认并提交"));
  await waitFor(() => expect(request).toHaveBeenCalledWith("/teacher/claims", {
    method: "POST", body: expect.objectContaining({replaces:null, work_key:"A-1", advisors:[
      {teacher_id:"first", percent:60}, {teacher_id:"second", percent:40}
    ]})
  }));
  expect(await screen.findByText(/登记成功/)).toBeInTheDocument();
});
