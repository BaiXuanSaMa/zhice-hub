import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { request } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/providers/auth-provider";

const path = "/student/quality";
const field = "mt-1 block w-full rounded-lg border border-line bg-surface p-2";
type DutySlot = {weekday:number;period:string;campus:string;account:string};
type Duty = {version:number;starts?:string;ends?:string;slots:DutySlot[]};
const days = ["一","二","三","四","五","六","日"];

export function QualityDuty({leader,org}:{leader:boolean;org:string}) {
  const { user } = useAuth();
  const query = useQuery({queryKey:["quality-duty",user?.user_id,org],queryFn:()=>request<Duty>(path+"/duty"),retry:false});
  const [notice,setNotice] = useState("");
  const [busy,setBusy] = useState(false);
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!query.data || busy) return;
    const data = new FormData(event.currentTarget);
    const lines = String(data.get("slots") ?? "").split(/\r?\n/).filter(line=>line.trim());
    if (lines.some(line=>line.split("|").length !== 4)) return setNotice("请按星期、节次、校区、账号填写每行。");
    const slots = lines.map(line=>{
      const [weekday,period,campus,account] = line.split("|").map(part=>part.trim());
      return {weekday:Number(weekday),period,campus,account};
    });
    if (!window.confirm(`保存本组织当前固定值班表，共 ${slots.length} 条？`)) return;
    setBusy(true);setNotice("");
    try {
      await request(path+"/duty", {method:"PUT",body:{starts:data.get("starts"),ends:data.get("ends"),slots,version:query.data.version}});
      await query.refetch();setNotice("固定值班已保存。");
    } catch (error) {setNotice(error instanceof Error ? error.message : "保存失败。");}
    finally {setBusy(false);}
  }
  return <details className="rounded-xl border border-line bg-surface p-4">
    <summary className="cursor-pointer font-semibold">{leader ? "固定值班表" : "我的固定值班"}</summary>
    {query.isLoading && <p>正在读取值班表…</p>}
    {query.isError && <button className="underline" onClick={()=>void query.refetch()}>读取失败，点击重试</button>}
    {query.data && <>
      {query.data.starts && <p className="my-2">{query.data.starts} 至 {query.data.ends}</p>}
      {query.data.slots.length ? <ul>{query.data.slots.map(slot=><li key={`${slot.account}-${slot.weekday}-${slot.period}`}>
        周{days[slot.weekday-1]} · {slot.period} · {slot.campus} · {slot.account}
      </li>)}</ul> : <p className="my-2">暂无固定值班。</p>}
      {leader && <form key={query.data.version} className="mt-3 grid gap-2" onSubmit={save}>
        <label>值班开始日期<input className={field} type="date" name="starts" required defaultValue={query.data.starts}/></label>
        <label>值班结束日期<input className={field} type="date" name="ends" required defaultValue={query.data.ends}/></label>
        <label>固定值班清单（星期填 1 至 7，每行如 1 | 一二节 | 甲区 | 试用账号）
          <textarea name="slots" className={field} rows={4} defaultValue={query.data.slots.map(slot=>
            `${slot.weekday} | ${slot.period} | ${slot.campus} | ${slot.account}`).join("\n")}/>
        </label>
        <Button disabled={busy} type="submit">保存固定值班表</Button>
      </form>}
    </>}
    <p role="status">{notice}</p>
  </details>;
}

type MaterialResult = {extension:"zip"|"xlsx"; content:string; preview:{rows:number; merged:number;
  issues:[string,string,number,string][]; groups:{campus:string;count:number}[]}};

export function QualityMaterials() {
  const [mode,setMode] = useState("split");
  const [result,setResult] = useState<MaterialResult>();
  const [notice,setNotice] = useState("");
  const [busy,setBusy] = useState(false);
  async function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const files = new FormData(event.currentTarget);
    setResult(undefined);setNotice("");setBusy(true);
    try {
      setResult(await request<MaterialResult>(path+"/materials", {method:"POST",query:{operation:mode},body:files}));
    } catch (error) {setNotice(error instanceof Error ? error.message : "材料预览未完成。");}
    finally {setBusy(false);}
  }
  function download(value:MaterialResult) {
    const bytes = Uint8Array.from(atob(value.content), char=>char.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bytes], {type:value.extension === "zip" ? "application/zip" :
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}));
    const link = document.createElement("a");
    link.href=url;link.download=`质检材料${value.extension === "zip" ? "拆分" : "合并"}.${value.extension}`;
    link.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
  }
  return <details className="rounded-xl border border-line bg-surface p-4">
    <summary className="cursor-pointer font-semibold">材料拆分与合并</summary>
    <form className="my-3 grid gap-2" onSubmit={preview} onChange={()=>setResult(undefined)}>
      <label>材料处理方式<select className={field} value={mode} disabled={busy} onChange={event=>setMode(event.target.value)}>
        <option value="split">按校区拆分</option><option value="merge">合并并核对重复</option>
      </select></label>
      <p>试用仅选择合成 XLSX。每份须有活动名称和校区列。</p>
      <label>材料工作簿<input key={mode} className={field} type="file" name="files" accept=".xlsx" multiple={mode === "merge"} disabled={busy} required/></label>
      <Button disabled={busy} type="submit">生成材料预览</Button>
    </form>
    <p role="status">{notice}</p>
    {result && <div className="space-y-2">
      <p>结果 {result.preview.rows} 行 · 合并精确重复 {result.preview.merged} 行 · 核对记录 {result.preview.issues.length} 条</p>
      {result.preview.groups.map(group=><p key={group.campus}>{group.campus} · {group.count} 行</p>)}
      {result.preview.issues.length > 0 && <ul className="max-h-44 overflow-auto">
        {result.preview.issues.map(([issue,file,row,title],index)=><li key={index}>{file} 第 {row} 行 · {title} · {issue}</li>)}
      </ul>}
      <Button type="button" onClick={()=>download(result)}>下载结果与核对明细</Button>
    </div>}
  </details>;
}
