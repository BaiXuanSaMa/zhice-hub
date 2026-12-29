import { useState } from "react";
import { Link } from "react-router-dom";
import { useWorkloadRules } from "@/hooks/queries";
import { useAuth } from "@/providers/auth-provider";
import { TeacherWorkloadPage } from "./workload";

export function TeacherWorkloadHome() {
  const { user } = useAuth();
  return user?.role === "teacher" && user.scope === "本人" ? <RuleLookup /> : <TeacherWorkloadPage />;
}

function RuleLookup() {
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [level, setLevel] = useState("");
  const [award, setAward] = useState("");
  const { data, isLoading, error } = useWorkloadRules();
  const terms = search.trim().split(/\s+/).filter(Boolean);
  const entries = Object.entries(data?.tables ?? {});
  const selected = entries.filter(([id]) => !category || category === id);
  const rows = selected.flatMap(([, table]) => table.rows);
  const getLevel = (row: typeof rows[number]) => row.level || String(row.type ?? "").match(/^(国家级|省级|校级)/)?.[0] || "";
  const getAward = (row: typeof rows[number]) => row.award || String(row.type ?? "");
  const levels = [...new Set(rows.map(getLevel).filter(Boolean))];
  const awards = [...new Set(rows.filter(row => !level || getLevel(row) === level).map(getAward).filter(Boolean))];
  const filtering = Boolean(category || level || award || terms.length);
  const tables = selected.map(([id, table]) => ({
    id, table, rows: table.rows.filter(row=>(!level || getLevel(row) === level) &&
      (!award || getAward(row) === award) && terms.every(term=>
      [table.caption, table.clause, row.level, row.award, row.type, row.points].join(" ").includes(term))),
  })).filter(group=>group.rows.length);
  return <main className="mx-auto max-w-4xl space-y-4">
    <h1 className="text-2xl font-semibold">指导教师制度查分</h1>
    {data && <p>{data.meta.doc_no} · {data.meta.title}</p>}
    <div className="flex flex-wrap gap-4 text-sm">
      <Link className="underline" to="/teacher/workload/personal">本人工作量及导出</Link>
      <Link className="underline" to="/teacher/claims">登记与审核成果</Link>
    </div>
    <div className="grid gap-3 text-sm sm:grid-cols-2">
      <label className="min-w-0 sm:col-span-2">成果类别
        <select className="mt-1 block w-full rounded-lg border border-line bg-surface p-2" value={category}
          onChange={e=>{ setCategory(e.target.value); setLevel(""); setAward(""); }}>
          <option value="">全部类别</option>
          {entries.map(([id,t])=><option key={id} value={id}>{t.caption}</option>)}
        </select>
      </label>
      <label className="min-w-0">级别
        <select className="mt-1 block w-full rounded-lg border border-line bg-surface p-2" value={level}
          onChange={e=>{ setLevel(e.target.value); setAward(""); }}>
          <option value="">全部级别</option>
          {levels.map(item=><option key={item}>{item}</option>)}
        </select>
      </label>
      <label className="min-w-0">获奖档次或项目类型
        <select className="mt-1 block w-full rounded-lg border border-line bg-surface p-2" value={award} onChange={e=>setAward(e.target.value)}>
          <option value="">全部档次</option>
          {awards.map(item=><option key={item}>{item}</option>)}
        </select>
      </label>
    </div>
    <label className="block">关键词（选填）
      <input className="mt-1 block w-full rounded-lg border border-line bg-surface p-2"
        placeholder="例如 省级 第一顺位" value={search} onChange={event=>setSearch(event.target.value)} />
    </label>
    {filtering && <button className="text-sm underline" onClick={()=>{setSearch("");setCategory("");setLevel("");setAward("");}}>清除筛选</button>}
    {isLoading && <p role="status">正在读取制度分值…</p>}
    {error && <p role="alert">{error.message}</p>}
    {data && !tables.length && <p>计分表中未找到对应档次。请核对成果类别和级别，并查看下方特殊项目。</p>}
    {tables.map(({id,table,rows})=><details key={id} open={filtering} className="rounded-xl border border-line p-4">
      <summary className="cursor-pointer font-medium">{table.caption}</summary>
      <p className="my-2 text-sm">{data?.meta.doc_no} · {table.clause} · 表{Number(id.slice(1))}</p>
      <table className="w-full text-left text-sm">
        <thead><tr><th>级别及档次</th><th>每项分值</th></tr></thead>
        <tbody>{rows.map((row,index)=><tr key={index} className="border-t border-line">
          <td className="py-1">{[row.level,row.award,row.type].filter(Boolean).join(" · ")}</td>
          <td>{row.points}</td>
        </tr>)}</tbody>
      </table>
    </details>)}
    {data?.special_rules && <section className="rounded-xl border border-line p-4 text-sm">
      <h2 className="font-semibold">社会实践及学生组织</h2>
      {Object.entries((data.special_rules.social_practice_team?.points ?? {}) as Record<string,number>).map(([name,points])=>
        <p key={name}>{name} · 每队 {points} 分</p>)}
      <p>校级学生组织 · 每年 {String(data.special_rules.student_org?.points_per_year ?? "待核")} 分，多职累加口径待核。</p>
      <p>依据第十二条（四）。</p>
    </section>}
  </main>;
}
