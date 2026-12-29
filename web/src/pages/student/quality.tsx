import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { request } from "@/lib/api";
import { useAuth } from "@/providers/auth-provider";
import { Button } from "@/components/ui/button";
import { QualityDuty, QualityMaterials } from "./quality-tools";

const path = "/student/quality";
type Task = { title: string; campus: string; campus_only?:boolean; avoid_college?:string };
type Item = Task & { account: string; support: boolean; monday?: string };
type Plan = { monday: string; tasks: Task[]; items: Item[]; published:boolean; preview_token:string;
  can_publish:boolean; differences:{title:string; campus:string; before:string|null; after:string|null}[]|null };
type History = {allowed:false} | {allowed:true; leader:boolean; org:string; items:Item[]};

function useSchedule() {
  const {user} = useAuth();
  return useQuery({
    queryKey: ["quality",user?.user_id],
    queryFn: ()=>request<History>(path),
    retry:false,
    enabled: !!user && !__USE_MOCK__,
  });
}

export function QualityLink() {
  const {data} = useSchedule();
  return data?.allowed ? <Link className="mb-4 inline-block font-semibold text-teal underline" to={path}>进入质检部工作安排台</Link> : null;
}

function Assignments({items}:{items:Item[]}) {
  return <ul className="divide-y divide-line rounded-xl border border-line bg-surface px-4">
    {items.map((item,i)=><li key={i} className="flex flex-wrap items-center justify-between gap-2 py-3">
      <span>{item.monday} · {item.campus} · {item.title}</span>
      <strong>{item.account} {item.support && "（机动支援）"}</strong>
    </li>)}
  </ul>;
}

export function QualityPage() {
  const {data,isLoading,refetch,isError} = useSchedule();
  const [draft,setDraft] = useState<Plan>();
  const [message,setMessage] = useState("");
  const [busy,setBusy] = useState(false);
  if (isLoading) return <p>正在读取组织安排…</p>;
  if (isError) return <button onClick={()=>void refetch()}>读取失败，点击重试</button>;
  if (!data?.allowed) return <p>本页仅供获授权的质检部成员使用。</p>;

  async function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const form = e.currentTarget;
    const fields = new FormData(form);
    const monday = String(fields.get("monday"));
    const compare_monday = String(fields.get("compare") || "") || undefined;
    let invalid = false;
    const tasks = String(fields.get("tasks")).trim().split(/\r?\n/).filter(s=>s.trim()).map(line=>{
      if (line.includes("|")) {
        const [campus,title,restriction,avoid_college,...extra] = line.split("|").map(part=>part.trim());
        invalid ||= extra.length > 0 || (!!restriction && restriction !== "限本校区");
        return {campus,title,campus_only:restriction === "限本校区",avoid_college:avoid_college || undefined};
      }
      const [campus,...title] = line.trim().split(/\s+/);
      return {campus, title:title.join(" ")};
    });
    if (invalid || !tasks.length || tasks.some(t=>!t.title || !t.campus)) return setMessage("请检查校区、任务名称和特殊岗位填写格式。");
    if (draft && !window.confirm("确认发布 "+monday+" 当周的 "+tasks.length+" 条安排？发布后本周不能重复发布。")) return;
    setBusy(true);
    setMessage("");
    try {
      const result = await request<Omit<Plan,"monday"|"tasks">>(path,{
        method:"POST", body:{monday,tasks,compare_monday,confirm:draft?.items.map(i=>i.account),preview_token:draft?.preview_token},
      });
      if (result.published) {
        setDraft(undefined);
        form.reset();
        setMessage("本周已发布，成员可查看本人安排。");
        await refetch();
      } else setDraft({monday,tasks,...result});
    } catch (error) {
      setDraft(undefined);
      setMessage(error instanceof Error ? error.message : "办理失败，请刷新核对");
    } finally { setBusy(false); }
  }

  return <main className="mx-auto max-w-4xl space-y-5 text-sm">
    <p>学生端 · 组织 {data.org}</p>
    <h1 className="text-2xl font-semibold">质检部工作安排台</h1>
    <QualityDuty leader={data.leader} org={data.org}/>
    {data.leader && <QualityMaterials />}
    {data.leader && <form onSubmit={submit} onChange={()=>setDraft(undefined)} className="space-y-4 rounded-xl border border-line bg-surface p-5">
      <fieldset disabled={busy} className="space-y-3">
        <label>起始周一<input name="monday" type="date" required className="mt-1 block rounded-lg border border-line p-2"/></label>
        <label className="block">每行一项任务，先填校区，再用空格分隔任务名
          <textarea name="tasks" rows={5} required maxLength={10000} className="mt-1 block w-full rounded-lg border border-line p-3" placeholder={"甲校区 周三核表\n乙校区 周四材料校对"}/>
        </label>
        <p>特殊岗位可用「校区 | 任务 | 限本校区 | 回避的学院」填写，两个限制可分别留空。</p>
        <label>与已发布台账对比（可选）<select name="compare" className="mt-1 block rounded-lg border border-line p-2">
          <option value="">不比较</option>
          {[...new Set(data.items.map(item=>item.monday).filter(Boolean))].map(day=><option key={day}>{day}</option>)}
        </select></label>
        {draft && <><h2 className="font-semibold">未发布草稿 · {draft.monday}</h2><Assignments items={draft.items}/>
          {draft.differences && <div><h3 className="font-semibold">台账差异</h3>
            {draft.differences.length ? <ul>{draft.differences.map(row=><li key={`${row.title}/${row.campus}`}>
              {row.campus} · {row.title} · {row.before || "无安排"} → {row.after || "无安排"}
            </li>)}</ul> : <p>与选定台账一致。</p>}
          </div>}
          {!draft.can_publish && <p>该周台账已发布，预览仅供比对。</p>}
        </>}
        <Button type="submit" disabled={draft?.can_publish === false}>{draft ? "确认并发布" : "生成排班预览"}</Button>
      </fieldset>
    </form>}
    <p role="status">{message}</p>
    <div className="flex items-center justify-between">
      <h2 className="font-semibold">{data.leader ? "本组织已发布台账" : "我的已发布任务"}</h2>
      <button onClick={()=>void refetch()}>刷新</button>
    </div>
    {data.items.length ? <Assignments items={data.items}/> : <p>暂无已发布安排。</p>}
  </main>;
}
