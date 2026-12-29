import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/providers/auth-provider";
import { API_BASE, request } from "@/lib/api";
import { Button } from "@/components/ui/button";

type Grant = {unit:string; form:string};
const states = {correction_draft:"更正版待公示",review:"已确认公示，待校级复核",returned:"已退回",approved:"复核通过",exported:"已生成导出文件，待确认报送",submitted:"已确认报送"};
type Report = Grant & {
  id:string; state:keyof typeof states; created:string; submitted?:string; supplement:boolean;
  correction:boolean; correction_reason?:string; replaces?:string; superseded_by?:string;
  items:{code:string; occurred:string; title:string}[];
};
type History = {original_owner:string; owner:string; events:{action:string;actor:string;date:string;detail?:{outgoing?:string;incoming?:string}}[]};
const labels = {publicize:"确认已公示无异议",approve:"复核通过",return:"退回",export:"确认全年日期并导出",submitted:"我已完成实际报送"};
const events: Record<string,string> = {...labels, publicized:"原批次已公示", correction_started:"创建更正版", handoff:"交接", superseded:"已由更正版替换"};
const input = "mt-2 block w-full rounded-lg border border-line bg-surface p-2";

function parseItems(value: FormDataEntryValue | null) {
  return String(value ?? "").split(/\r?\n/).filter(line=>line.trim()).map(line=>{
    const [code, occurred,...title] = line.trim().split(/\s+/);
    return {code, occurred, title:title.join(" ")};
  });
}

export function Reports({grants}:{grants?:Grant[]}) {
  const { user } = useAuth();
  const admin = user?.role==="admin";
  const [busy,setBusy] = useState(false);
  const [status,setStatus] = useState("");
  const [historyId, setHistoryId] = useState<string>();
  const list = useQuery({
    queryKey:["reports",user?.user_id],
    queryFn:()=>request<Report[]>("/reports"),retry:false,enabled:!__USE_MOCK__,
  });
  const history = useQuery({queryKey:["report-history",user?.user_id,historyId],
    queryFn:()=>request<History>(`/reports/${historyId}/history`), enabled:admin && !!historyId, retry:false});
  async function save(url:string, body:object, done:(data:{xlsx?:string})=>void) {
    if (busy) return;
    setBusy(true);
    setStatus("");
    try {
      if (!window.isSecureContext) throw new Error("请使用 HTTPS 或本机试用环境。");
      const data = await request<{xlsx?:string}>(url,{method:"POST",body});
      done(data);
      await list.refetch();
      if (historyId) await history.refetch();
    } catch(error) {
      setStatus(error instanceof Error ? error.message : "请求失败，请刷新核对。");
    } finally {setBusy(false);}
  }
  function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    const [unit,code] = String(data.get("scope")).split("/");
    const items = parseItems(data.get("items"));
    if (!items.length || items.some(i=>!i.title)) return setStatus("请按每行一项填写编号、日期和成果名称。");
    if (!window.confirm(unit+" · 表 "+code+" 共 "+items.length+" 项，确认已内部公示无异议并提交校级复核？")) return;
    void save("/reports",{unit,form:code,items,publicized:data.has("publicized")},()=>{
      form.reset();setStatus("已提交校级复核。");
    });
  }
  function correct(event: FormEvent<HTMLFormElement>, row: Report) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const items = parseItems(data.get("replacement-items"));
    if (items.some(item=>!item.title)) return setStatus("请按每行一项填写编号、日期和成果名称。");
    if (!window.confirm(`创建 ${items.length} 项的整批更正版并交给指定经办人公示？`)) return;
    void save(`/reports/${row.id}/correction`, {items, username:data.get("operator"), reason:data.get("reason")}, ()=>{
      form.reset(); setStatus("更正版已创建，等待经办人公示。当前已报版本继续计入统计。");
    });
  }
  function act(row:Report,action:keyof typeof labels) {
    const message = action==="export" ? "确认统计范围为 2026 年 1 月 1 日至 12 月 31 日，补报单列。导出不会自动发送。"
      : action==="submitted" ? "仅在已实际向学校报送后确认。系统将记录当前时间并锁定该批次。" : "请核对编号、成果、日期和公示依据。";
    if (!window.confirm(row.unit+" · 表 "+row.form+" · "+labels[action]+"？"+message)) return;
    void save("/reports/"+row.id,{action,confirmed_end:action==="export"?"2026-12-31":undefined},data=>{
      if (data.xlsx) {
        const bytes = Uint8Array.from(atob(data.xlsx), c=>c.charCodeAt(0));
        const link = document.createElement("a");
        link.href = URL.createObjectURL(new Blob([bytes],{type:"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}));
        link.download = "2026-"+row.unit+"-"+row.form+"-"+row.id.slice(0,8)+".xlsx";
        link.click();
        setTimeout(()=>URL.revokeObjectURL(link.href),30000);
      }
      setStatus(data.xlsx ? "文件已生成。请核对下载结果，完成实际报送后再确认。" : "操作已记录。");
    });
  }
  return <details className="my-4 rounded-xl border border-line p-4 text-sm">
    <summary className="cursor-pointer font-semibold">{admin?"校级复核 · 部门公示成果":"部门报送 · 2026 年度成果"}</summary>
    <p className="my-3">全年统计。12 月 25 日 17 时为报送截止时间。按北京时间区分补报，不含教师分值。试用仅填虚构成果，系统不会自动向学校发送。</p>
    {!admin && grants?.length ? <form className="space-y-3" onSubmit={submit}>
      <label>责任部门和联系函表号<select required name="scope" className={input}>
        {grants.map(g=><option key={g.unit+g.form} value={g.unit+"/"+g.form}>{g.unit} · 表 {g.form}</option>)}
      </select></label>
      <p>每行一个成果，按年度统一编号、实际日期、成果名称填写，用空格分隔。同一团队多级成果先核定最高级别，联合活动请先去重。名称相同的成果按编号计数。</p>
      <textarea aria-label="成果记录" required rows={4} className={input} name="items" placeholder="TEST-001 2026-01-15 虚构活动"/>
      <label className="block"><input required type="checkbox" name="publicized"/> 已核对佐证材料，部门内部公示无异议</label>
      <Button type="submit" disabled={busy}>提交校级复核</Button>
    </form> : null}
    <p role="status" className="my-3">{status}</p>
    <button onClick={()=>void list.refetch()} className="underline">刷新批次</button>
    {list.isError && <p>未能读取批次，请重试。</p>}
    {list.data?.length===0 && <p>暂无批次。</p>}
    {list.data?.map(row=><article key={row.id} className="mt-4 space-y-2 border-t border-line pt-3">
      <strong>{row.unit} · 表 {row.form} · {row.items.length} 项 · {row.superseded_by ? "已更正，原版留档" : states[row.state]}</strong>
      {row.correction && <p>整批更正 · {row.correction_reason}</p>}
      {admin && <p className="break-all">批次 {row.id}{row.replaces && ` · 替换 ${row.replaces}`}{row.superseded_by && ` · 更正版 ${row.superseded_by}`}</p>}
      <p>{row.created.slice(0,16).replace("T"," ")} {row.supplement?"补报批次":""}</p>
      {row.submitted && <p>报送确认时间 {row.submitted.slice(0,16).replace("T"," ")}</p>}
      <ul className="max-h-56 overflow-auto">{row.items.map(i=><li key={i.code}>{i.code} · {i.occurred} · {i.title}</li>)}</ul>
      <div className="flex flex-wrap gap-2">
        {admin && row.state==="review" && <>
          <Button disabled={busy} onClick={()=>act(row,"approve")}>{labels.approve}</Button>
          <Button disabled={busy} variant="outline" onClick={()=>act(row,"return")}>{labels.return}</Button>
        </>}
        {admin && row.state==="correction_draft" && <Button disabled={busy} variant="outline" onClick={()=>act(row,"return")}>退回更正草稿</Button>}
        {admin && row.correction && ["approved","exported"].includes(row.state) &&
          <Button disabled={busy} variant="outline" onClick={()=>act(row,"return")}>退回未报更正版</Button>}
        {!admin && row.state==="correction_draft" && <Button disabled={busy} onClick={()=>act(row,"publicize")}>{labels.publicize}</Button>}
        {!admin && ["approved","exported"].includes(row.state) && <Button disabled={busy} onClick={()=>act(row,"export")}>{labels.export}</Button>}
        {!admin && row.state==="exported" && <Button disabled={busy} variant="outline" onClick={()=>act(row,"submitted")}>{labels.submitted}</Button>}
      </div>
      {admin && <div className="space-y-2">
        <button className="underline" onClick={()=>setHistoryId(historyId===row.id ? undefined : row.id)}>查看办理记录</button>
        {historyId===row.id && <div className="space-y-1">
          {history.isLoading && <p>正在读取办理记录…</p>}
          {history.isError && <p role="alert">{history.error.message}</p>}
          {history.data && <>
            <p>初始经办人 {history.data.original_owner} · 当前经办人 {history.data.owner}</p>
            <ul>{history.data.events.map((event, index)=><li key={index}>
              {new Date(event.date).toLocaleString("zh-CN")} · {event.actor} · {events[event.action.slice(7)] || event.action}
              {event.action === "report.handoff" && ` · ${event.detail?.outgoing} → ${event.detail?.incoming}`}
            </li>)}</ul>
          </>}
        </div>}
        {row.state==="submitted" && <a className="block underline" href={`${API_BASE}/reports/${row.id}/archive.xlsx`}>下载该版本存档</a>}
        {row.state==="submitted" && !row.superseded_by && <details>
          <summary className="cursor-pointer">创建整批更正版</summary>
          <form className="space-y-2" onSubmit={event=>correct(event,row)}>
            <label>当前经办人账号<input name="operator" required className={input}/></label>
            <label>更正原因<input name="reason" required maxLength={300} className={input}/></label>
            <label>更正后的完整清单（全部撤回时留空）
              <textarea name="replacement-items" rows={4} className={input} defaultValue={row.items.map(item=>`${item.code} ${item.occurred} ${item.title}`).join("\n")}/>
            </label>
            <Button disabled={busy} type="submit">交给经办人公示</Button>
          </form>
        </details>}
      </div>}
    </article>)}
  </details>;
}
