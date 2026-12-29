import { Reports } from "./reports";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/providers/auth-provider";
import { API_BASE, request } from "@/lib/api";
import { Button } from "@/components/ui/button";

const endpoint = "/teacher/claims";
const input = "mt-1 block w-full rounded-lg border border-line bg-surface p-2";
const actions = { confirm: "确认参与及比例", approve: "审核通过并计入", return: "退回重填" };
const states = { confirm: "待成员确认", review: "待学院审核", approved: "已通过", returned: "已退回", replaced: "已被替换" };
const kinds = [
  ["高级别学科竞赛", "high_excellent", "high_discipline"],
  ["一般性学科竞赛", "general", "general_discipline"],
  ["顶级赛事 · 突破", "high_breakthrough", "top_competition"],
  ["顶级赛事 · 优秀", "high_excellent", "top_competition"],
  ["挑战杯专项", "high_excellent", "challenge_cup_special"],
  ["体育艺术", "high_excellent", "arts_sports"],
  ["大创及攀登结题", "high_excellent", "dachuang"],
  ["校级大创结题", "general", "school_dachuang"],
  ["社会实践与志愿服务重点团队", "high_excellent", "social_practice"],
];
type Entry = {
  id: number; version: number; title: string; work_key: string; occurred: string;
  category: string; competition_type: string; subcategory: string; level: string; award: string;
  advisors: { teacher_id: string; percent: number }[]; confirmed: string[];
  estimate?: { detail:string; base:number; points:number[] } | null;
  limit_hint?: { lowest:number; keys:string[]; higher:boolean };
  previous?: {id:number; title:string; level:string; award:string; reason:string; advisors:{teacher_id:string;percent:number}[]} | null;
  actions: (keyof typeof actions)[]; state: keyof typeof states;
};

export function ClaimsPage() {
  const { user } = useAuth();
  const client = useQueryClient();
  const current = new Date().getFullYear();
  const [year, setYear] = useState(current);
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState("");
  const [count, setCount] = useState(1);
  const [kind, setKind] = useState(0);
  const practice = kinds[kind][2] === "social_practice";
  const list = useQuery({
    queryKey: ["claims", user?.user_id, year],
    queryFn: () => request<Entry[]>(endpoint, { query: { year } }),
    retry: false,
  });

  async function save(path: string, body: object, success: () => void) {
    if (pending) return;
    setPending(true);
    setNotice("");
    try {
      await request(path, { method: "POST", body });
      success();
      await client.invalidateQueries();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "提交失败，请核对后重试");
    } finally {
      setPending(false);
    }
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    const field = (name: string) => String(fields.get(name) ?? "").trim();
    const [, category, competition_type] = kinds[Number(field("kind"))];
    const advisors = fields.getAll("teacher").map((id, index) => ({
      teacher_id: String(id).trim(), percent: Number(fields.getAll("percent")[index]),
    }));
    void save(endpoint, {
      replaces: Number(field("replaces")) || null, reason: field("reason"),
      category, competition_type, advisors, title: field("title"), work_key: field("key"),
      occurred: field("date"), level: field("level"), award: field("award"), subcategory: field("sub"),
    }, () => {
      setYear(Number(field("date").slice(0, 4)));
      setNotice("登记成功。所有成员确认后，由学院审核。");
      form.reset();
      setKind(0);
      setCount(1);
    });
  }

  return <main className="mx-auto max-w-4xl space-y-5 text-sm text-ink">
    <Link className="underline" to="/teacher/workload">返回指导工作量</Link>
    <h1 className="text-2xl font-semibold">登记与审核成果</h1>
    <DepartmentPreview />
    <details className="rounded-xl border border-line bg-surface p-5">
      <summary className="cursor-pointer font-semibold">登记获奖、结题或重点团队立项成果</summary>
      <form onSubmit={submit} className="mt-4 space-y-4">
        <p>由第一指导教师提交。请使用试用编号，不填写身份证号、联系方式或学生名单。同一作品各级获奖沿用同一编号。</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <label>成果名称<input className={input} name="title" required maxLength={160}/></label>
          <label>作品编号<input className={input} name="key" required pattern="[A-Za-z0-9_\-]{1,64}" placeholder="字母、数字、下划线或短横线"/></label>
          <label>{practice ? "立项日期" : "获奖或结题日期"}<input className={input} name="date" type="date" min="2024-03-01" required/></label>
          <label>成果类型<select name="kind" value={kind} onChange={e=>setKind(Number(e.target.value))} className={input}>{kinds.map(([name], i) =>
            <option key={name} value={i}>{name}</option>)}</select></label>
          {practice ? <>
            <label>立项级别<select name="level" className={input} required defaultValue="">
              <option value="">按立项文件选择</option>
              {["校级重点团队","省级重点团队","国家级重点团队"].map(level=><option key={level}>{level}</option>)}
            </select></label>
            <label><input name="sub" type="checkbox" required value="已立项且非教学计划内实践"/> 确认已立项且非教学计划内实践。每队限 1 至 2 位教师，同年同队沿用统一编号，晋级请申请替换。</label>
          </> : <div key={kind} className="contents">
            <label>赛事或项目子类<input className={input} name="sub" placeholder="如中国国际大学生创新大赛"/></label>
            <label>级别<input name="level" className={input} placeholder="如省级"/></label>
            <label>奖项或名次（结题可留空）<input name="award" className={input} placeholder="如第一顺位奖"/></label>
            {kinds[kind][2] === "general_discipline" && <p>网络知识比赛、有奖征文、学生工作活动集体获奖等原则上不计入，请先核实。</p>}
          </div>}
        </div>
        <fieldset className="space-y-2 rounded-lg border border-line p-3">
          <legend>替换申请（可选）</legend>
          <p>同一作品晋级或首位同类已满四项时，可从下方所选年度的记录中提议替换。新旧成员均需确认，学院复审通过前原记录继续有效。</p>
          <select aria-label="拟替换成果" name="replaces" className={input}>
            <option value="">新增成果，不替换</option>
            {list.data?.filter(item=>item.state==="approved" && item.advisors[0]?.teacher_id===user?.teacher_id)
              .map(item=><option key={item.id} value={item.id}>{item.occurred} · {item.work_key} · {item.title} · {item.level} {item.award}</option>)}
          </select>
          <label>替换理由<input name="reason" className={input} maxLength={160} placeholder="申请替换时必填"/></label>
        </fieldset>
        <p>首位至少占 40%，按比例从高到低排列，合计 100%。提交即确认本人比例。</p>
        {Array.from({ length: count }, (_, i) => <div key={i} className="grid grid-cols-2 gap-3">
          <label>第 {i+1} 位教师编号<input name="teacher" required readOnly={!i} defaultValue={i ? "" : user?.teacher_id ?? ""} className={input}/></label>
          <label>分配比例（%）<input name="percent" className={input} type="number" min={i ? 1 : 40} max={100} required defaultValue={i ? "" : 100}/></label>
        </div>)}
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="outline" disabled={count >= (practice ? 2 : 30)} onClick={()=>setCount(count+1)}>增加教师</Button>
          <Button type="button" variant="outline" disabled={count===1} onClick={()=>setCount(count-1)}>移除末位</Button>
          <Button type="submit" disabled={pending}>确认并提交</Button>
        </div>
      </form>
    </details>
    {notice && <p role="status" className="rounded-lg border border-line p-3">{notice}</p>}
    <div className="flex items-center gap-4">
      <h2 className="text-lg font-semibold">本人参与及待审核成果</h2>
      <select aria-label="成果年度" value={year} onChange={e=>setYear(Number(e.target.value))}>
        {Array.from({length: current-2023}, (_,i)=><option key={i}>{current-i}</option>)}
      </select>
      <button onClick={()=>void list.refetch()}>刷新</button>
    </div>
    {list.isLoading && <p>读取中…</p>}
    {list.isError && <p role="alert">读取失败，请核对试用教师身份后刷新。</p>}
    {list.data?.length === 0 && <p>本年度暂无记录。</p>}
    {list.data?.map(item => <article key={item.id} className="space-y-2 break-words rounded-xl border border-line bg-surface p-5">
      <h3 className="font-semibold">{item.title} · {states[item.state]}</h3>
      {item.previous && <div className="rounded-lg border border-line p-3">
        <p>替换申请 · {item.previous.reason}</p>
        <p>原记录《{item.previous.title}》{item.previous.level} {item.previous.award}</p>
        <p>原成员 {item.previous.advisors.map(a=>a.teacher_id+" "+a.percent+"% "+(item.confirmed.includes(a.teacher_id)?"已确认":"未确认")).join(" / ")}</p>
        <p>复审通过后，原记录不再计分，未列入新记录的原成员也将失去该项分值。</p>
      </div>}
      <p>{item.occurred} · {item.work_key} · {kinds.find(k=>k[1]===item.category && k[2]===item.competition_type)?.[0]} {item.subcategory} {item.level} {item.award}</p>
      {item.estimate && <p>按现行规则试算 · {item.estimate.detail}。以已审核的年度统计为准。</p>}
      {item.state === "approved" && item.advisors.some(a => a.teacher_id === user?.teacher_id) &&
        <a className="underline" href={API_BASE + "/teacher/workload/approval/" + item.id + ".pdf"}>下载本人审批附表（PDF）</a>}
      <p>{item.advisors.map((a,i)=>a.teacher_id+" "+a.percent+"% "+(item.estimate ? item.estimate.points[i]+" 分 " : "")+(item.confirmed.includes(a.teacher_id)?"已确认":"未确认")).join(" / ")}</p>
      {item.limit_hint && <p className="rounded-lg border border-line p-3">首位同类已满 4 项。已通过项目最低基准分为 {item.limit_hint.lowest} 分（{item.limit_hint.keys.join("、")}）。
        {item.limit_hint.higher ? "本项基准分较高，可核对各人分配后考虑替换。" : "本项基准分未超过最低项，建议保留原记录。"}
        系统不会自动更换。需调整时请先退回本项，再由首位教师提请替换。</p>}
      <div className="flex flex-wrap gap-2">{item.actions.map(action=>
        <Button key={action} disabled={pending} variant={action==="return"?"outline":"primary"} onClick={()=>{
          if (window.confirm("《"+item.title+"》"+actions[action]+"？")) {
            void save(endpoint+"/"+item.id, {action, version:item.version}, ()=>setNotice("已办理《"+item.title+"》"+actions[action]));
          }
        }}>{actions[action]}</Button>)}</div>
    </article>)}
  </main>;
}

type Grant = { unit: string; form: string };
type Preview = Grant & { candidates: number[]; check: number[]; notice: string };

function DepartmentPreview() {
  const { user } = useAuth();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<Preview>();
  const [error, setError] = useState("");
  const grants = useQuery({
    queryKey: ["report-grants", user?.user_id],
    queryFn: () => request<Grant[]>("/trial/reports"),
    retry: false,
  });
  if (!grants.data?.length) return null;
  async function preview(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    setBusy(true);
    setResult(undefined);
    setError("");
    try {
      if (!window.isSecureContext) throw new Error("请使用 HTTPS 或本机试用环境。");
      const body = new FormData(form);
      const [unit, code] = String(body.get("scope")).split("/");
      body.delete("scope");
      setResult(await request<Preview>("/trial/reports/preview", {method:"POST", body, query:{ unit, form:code }}));
      form.reset();
    } catch (err) {
      setError(err instanceof Error ? err.message : "预检失败");
    } finally { setBusy(false); }
  }
  return <><Reports grants={grants.data}/><details className="rounded-xl border border-line p-4">
    <summary className="cursor-pointer font-semibold">部门报送 · 2026 年模板预检</summary>
    <p className="my-3">选择授权范围内的原名模板。试用时仅使用空白模板或虚构数据。预检会将文件发送到当前应用后端，只返回行号，不生成正式报表。</p>
    <form onSubmit={preview} className="space-y-3">
      <select aria-label="部门及联系函表号" className={input} name="scope">{grants.data.map(g=>
        <option key={g.unit+g.form} value={g.unit+"/"+g.form}>{g.unit} · 表 {g.form}</option>)}</select>
      <input className={input} type="file" name="file" accept=".xlsx" required/>
      <Button disabled={busy} type="submit">检查模板</Button>
    </form>
    {error && <p role="alert">{error}</p>}
    {result && <div role="status" className="mt-3">
      <p>{result.unit} · 表 {result.form} · 标题候选 {result.candidates.length} 行</p>
      <p>标题异常行 {result.check.join("、") || "无"}</p>
      <p>{result.notice}</p>
    </div>}
  </details></>;
}
