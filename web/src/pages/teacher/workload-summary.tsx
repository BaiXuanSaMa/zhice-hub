import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { API_BASE, request } from "@/lib/api";
import { useAuth } from "@/providers/auth-provider";

type Row = { college: string | null; projects: number; points: number };
type Summary = {
  scope: string; year: number; projects: number; points: number;
  colleges: Row[]; teachers: (Row & { teacher_id: string })[];
};
type Department = {unit:string; form:string; reported_batches:number; reported_items:number; pending_batches:number};

export function WorkloadSummaryPage() {
  const { user } = useAuth();
  const current = new Date().getFullYear();
  const [year, setYear] = useState(current);
  const { data, isLoading, error } = useQuery({
    queryKey: ["workload-summary", user?.user_id, year],
    queryFn: () => request<Summary>("/teacher/workload/summary", { query: { year } }),
    retry: false,
  });
  const departments = useQuery({queryKey:["department-statistics", user?.user_id, year],
    queryFn:()=>request<Department[]>("/reports/statistics", {query:{year}}),
    enabled:user?.role === "admin", retry:false});
  return <main className="mx-auto max-w-4xl space-y-5">
    <Link to="/teacher/workload" className="text-sm underline">返回指导工作量</Link>
    <h1 className="text-2xl font-semibold">年度工作量汇总</h1>
    <label>统计年度 <select value={year} onChange={event => setYear(Number(event.target.value))}>
      {Array.from({ length: current - 2023 }, (_, i) => <option key={i}>{current - i}</option>)}
    </select></label>
    {isLoading && <p role="status">正在读取汇总…</p>}
    {error && <p role="alert">{error.message}</p>}
    {data && <>
      <section className="rounded-xl border border-line bg-surface p-4">
        <h2 className="text-lg font-semibold">{data.scope} · {data.year} 年</h2>
        <p>已审核成果 {data.projects} 项，计入 {data.points} 分。</p>
        <p className="mb-2 text-sm text-muted">跨学院合作按教师所属学院分配分值。同一成果在全校只计一项。</p>
        <a className="underline" href={API_BASE + "/teacher/workload/summary.csv?year=" + year}>导出汇总 CSV</a>
      </section>
      {data.projects === 0 ? <p>本年度暂无可计入的成果。</p> :
        [ { title: "按学院", rows: data.colleges.map(row => ({ ...row, label: row.college || "学院待核" })) },
          { title: "按教师", rows: data.teachers.map(row => ({ ...row, label: (row.college || "学院待核") + " · " + row.teacher_id })) }
        ].map(group => <section key={group.title} className="rounded-xl border border-line bg-surface p-4">
          <h2 className="mb-2 font-semibold">{group.title}</h2>
          <table className="w-full text-left text-sm"><thead><tr>
            <th>{group.title === "按学院" ? "学院" : "学院及教师编号"}</th><th>成果数</th><th>分值</th>
          </tr></thead><tbody>{group.rows.map(row => <tr key={row.label} className="border-t border-line">
            <td className="break-all py-2">{row.label}</td><td>{row.projects}</td><td>{row.points}</td>
          </tr>)}</tbody></table>
        </section>)}
    </>}
    {user?.role === "admin" && <section className="rounded-xl border border-line bg-surface p-4">
      <h2 className="text-lg font-semibold">部门报送统计</h2>
      <p className="mb-2 text-sm">按责任部门和表号统计。与学院审核成果的来源对应待确认。</p>
      {departments.isLoading && <p role="status">正在读取报送状态…</p>}
      {departments.error && <p role="alert">{departments.error.message}</p>}
      {departments.data?.length === 0 && <p>本年度暂无部门报送记录。</p>}
      {!!departments.data?.length && <table className="w-full text-left text-sm"><thead><tr>
        <th>责任部门及表号</th><th>已报批次</th><th>已报项数</th><th>办理中批次</th>
      </tr></thead><tbody>{departments.data.map(row=><tr key={`${row.unit}-${row.form}`} className="border-t border-line">
        <td className="py-2">{row.unit} · {row.form}</td><td>{row.reported_batches}</td>
        <td>{row.reported_items}</td><td>{row.pending_batches}</td>
      </tr>)}</tbody></table>}
    </section>}
  </main>;
}

