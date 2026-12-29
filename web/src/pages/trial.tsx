import { Reports } from "./teacher/reports";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { API_BASE, request } from "@/lib/api";

const input = "mt-1 block w-full rounded-lg border border-line bg-surface p-3 text-ink";
const duties = { student: "普通学生", member: "质检部成员", leader: "质检部负责人", teacher: "指导教师", reviewer: "学院审核教师" };

export function TrialPage({ admin = false }: { admin?: boolean }) {
  const [duty, setDuty] = useState("student");
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState("");
  const [issued, setIssued] = useState<{code: string; username: string}>();
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (pending) return;
    const form = e.currentTarget;
    const body = Object.fromEntries(new FormData(form));
    setNotice("");
    setIssued(undefined);
    setPending(true);
    try {
      if (!window.isSecureContext) throw new Error("请使用 HTTPS 或本机试用环境。");
      if (admin) {
        const invite = body.campuses ? {...body, campuses: String(body.campuses).split(/[,，、]/).map(c=>c.trim()).filter(Boolean)} : body;
        setIssued(await request<{code: string; username: string}>("/trial/invite", {method:"POST", body:invite}));
        setDuty("student");
      } else {
        await request("/trial/activate", {method:"POST", body});
        setNotice("账号已激活，请按分配的身份登录。");
      }
      form.reset();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "提交未成功，请稍后重试");
    } finally { setPending(false); }
  }
  return (
    <section className="mx-auto max-w-lg rounded-2xl border border-line bg-surface p-7 text-ink shadow-sm my-10">
      <p className="text-sm text-teal">智策中枢 · 平台演示</p>
      <h1 className="my-3 font-serif text-2xl font-semibold">{admin ? "邀请试用成员" : "激活试用账号"}</h1>
      <p className="text-sm text-muted">{admin ? "核实身份后分配权限。请使用独立的试用编号，邀请码仅显示一次，有效期 24 小时。" : "尚未接入学校统一认证。请勿使用学校密码。质检部成员和负责人选择学生身份登录。"}</p>
      <form onSubmit={submit} className="my-5 grid gap-4 text-sm">
        <label>试用账号<input name="username" className={input} required pattern="[a-zA-Z0-9_\-]{3,40}" autoComplete="off" /></label>
        {admin ? <>
          <label>所属学院<input className={input} name="college" minLength={2} maxLength={60} required /></label>
          <label>授权身份<select name="duty" value={duty} onChange={e=>setDuty(e.target.value)} className={input}>{Object.entries(duties).map(([key,text])=><option key={key} value={key}>{text}</option>)}</select></label>
          {(duty==="member" || duty==="leader") && <>
            <label>组织编号<input className={input} required name="org" pattern="[a-zA-Z0-9_\-]{2,40}" placeholder="同组织须保持一致，区分大小写"/></label>
            <label>值班校区<input className={input} required name="campuses" placeholder="多个校区用逗号分隔"/></label>
          </>}
        </> : <>
          <label>一次性邀请码<input className={input} name="code" type="password" autoComplete="one-time-code" required /></label>
          <label>独立密码（12 至 128 位，至少 6 种不同字符）<input className={input} type="password" name="password" minLength={12} maxLength={128} autoComplete="new-password" required /></label>
        </>}
        <button className="rounded-lg bg-brand p-3 text-white" disabled={pending}>{pending ? "处理中…" : admin ? "生成邀请" : "激活账号"}</button>
      </form>
      <div role="status" className="mb-4 break-all text-sm">{notice}
        {issued && <div className="rounded-lg bg-teal-soft p-4"><p>{issued.username} 的一次性邀请码</p><code>{issued.code}</code>
          <button className="block mt-3 underline" onClick={()=>setIssued(undefined)}>关闭并隐藏</button></div>}
      </div>
      {admin && <><TrialAccountManagement /><ClaimImport /><ReportGrant /><Reports /></>}
      {!admin && <Link to="/login" className="text-teal underline">返回登录</Link>}
    </section>
  );
}

function TrialAccountManagement() {
  const [operation,setOperation] = useState("reissue");
  const [notice,setNotice] = useState("");
  const [issued,setIssued] = useState<{username:string;code:string}>();
  const [busy,setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const username = String(data.get("account-username"));
    const action = operation === "disable" ? "停用账号并终止已有会话" : "变更归属并要求重新登录";
    if (operation !== "reissue" && !window.confirm(`确认对 ${username} 执行${action}？`)) return;
    setIssued(undefined); setNotice(""); setBusy(true);
    try {
      if (!window.isSecureContext) throw new Error("请使用 HTTPS 或本机试用环境。");
      if (operation === "reissue") {
        setIssued(await request<{username:string;code:string}>("/trial/invite/reissue", {method:"POST",body:{username}}));
      } else {
        const org = String(data.get("move-org") ?? "").trim();
        const body = operation === "move" ? {username, college:data.get("move-college"), org:org || undefined,
          campuses:String(data.get("move-campuses") ?? "").split(/[,，、]/).map(c=>c.trim()).filter(Boolean),
          retain_leader:data.has("retain-leader")} : {username};
        await request(`/trial/accounts/${operation}`, {method:"POST",body});
        setNotice(operation === "disable" ? "账号已停用，旧会话已失效。" : "归属已更新，请通知试用人员重新登录。");
      }
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "操作未完成，请核对账号。");
    } finally { setBusy(false); }
  }
  return <details className="my-4 border-t border-line pt-4 text-sm">
    <summary className="cursor-pointer font-semibold">管理试用账号</summary>
    <form className="mt-3 grid gap-3" onSubmit={submit}>
      <label>账号操作<select className={input} value={operation} onChange={event=>{
        setOperation(event.target.value);setIssued(undefined);setNotice("");
      }}>
        <option value="reissue">重发已过期邀请</option><option value="disable">停用试用账号</option><option value="move">变更学院或质检组织</option>
      </select></label>
      <label>要管理的试用账号<input className={input} name="account-username" required autoComplete="off"/></label>
      {operation === "move" && <>
        <label>变更后的所属学院<input className={input} name="move-college" required minLength={2} maxLength={60}/></label>
        <label>质检组织编号（仅变更组织或值班校区时填写）<input className={input} name="move-org"/></label>
        <label>质检值班校区<input className={input} name="move-campuses" placeholder="多个校区用逗号分隔"/></label>
        <label><input type="checkbox" name="retain-leader"/> 为跨组的原负责人明确授予新组负责人权限</label>
      </>}
      <button className="rounded-lg bg-brand p-3 text-white" disabled={busy}>确认账号操作</button>
    </form>
    <p role="status">{notice}</p>
    {issued && <div className="mt-2 break-all rounded-lg bg-teal-soft p-4">
      <p>{issued.username} 的新邀请码，有效期 24 小时</p><code>{issued.code}</code>
      <button className="mt-3 block underline" onClick={()=>setIssued(undefined)}>关闭并隐藏邀请码</button>
    </div>}
  </details>;
}

function ReportGrant() {
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const units = ["双创", "团委", "学工", "教务"];
  const options = [["1-1","1-2","1-3","1-4","1-5","1-6"], ["2-1","2-2","2-3","2-4"], ["2-4"], ["2-5","2-6"]];
  const [index, setIndex] = useState(0);
  async function update(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fields = new FormData(e.currentTarget);
    const scope = {unit: units[index], form: fields.get("form")};
    const op = fields.get("op");
    const username = fields.get("username");
    const handoff = op === "handoff";
    const incoming = fields.get("incoming");
    const action = handoff ? `将 ${username} 的报送权限及在办批次交接给 ${incoming}` :
      `${op === "grant" ? "授予" : "撤销"} ${username} 的报送权限`;
    if (!window.confirm(`${scope.unit} · 表 ${scope.form} · ${action}？`)) return;
    setBusy(true);
    setNotice("");
    try {
      if (!window.isSecureContext) throw new Error("请使用 HTTPS 或本机试用环境。");
      if (handoff) {
        const result = await request<{transferred:number}>("/reports/handoff", {
          method:"POST", body:{...scope, outgoing:username, incoming},
        });
        setNotice(`已交接权限及 ${result.transferred} 个在办批次。`);
      } else {
        await request("/trial/report-grant", {method:"POST", body:{...scope, username, enabled:op === "grant"}});
        setNotice(op === "grant" ? "已授予该表报送权" : "已撤销该表报送权");
      }
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "未完成操作");
    } finally { setBusy(false); }
  }
  const [operation, setOperation] = useState("");
  return <details className="border-t border-line pt-4 text-sm">
    <summary className="cursor-pointer font-semibold">管理部门报送权限</summary>
    <form className="mt-3 grid gap-3" onSubmit={update}>
      <p>仅限已激活的教师账号。按联系函编号逐表授权，学院审核权限不包含报送权。</p>
      <label>教师试用账号<input name="username" className={input} required/></label>
      <label>责任部门<select className={input} value={index} onChange={e=>setIndex(Number(e.target.value))}>
        {units.map((unit,i)=><option key={unit} value={i}>{unit}</option>)}</select></label>
      <label>联系函表号<select key={index} className={input} name="form">{options[index].map(code=><option key={code}>{code}</option>)}</select></label>
      <label>操作<select name="op" className={input} required value={operation} onChange={e=>setOperation(e.target.value)}><option disabled value="">请选择</option><option value="grant">授予</option><option value="revoke">撤销</option><option value="handoff">交接给新经办人</option></select></label>
      {operation === "handoff" && <label>接任教师试用账号<input name="incoming" className={input} required/></label>}
      <button className="rounded-lg bg-brand p-3 text-white" disabled={busy}>确认操作</button>
      <p role="status">{notice}</p>
    </form>
  </details>;
}

function ClaimImport() {
  const [file, setFile] = useState<File>();
  const [previewed,setPreviewed] = useState(false);
  const [busy,setBusy] = useState(false);
  const [status,setStatus] = useState("");
  const path = "/trial/import-claims";
  async function submit(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!file || busy) return;
    const form = e.currentTarget;
    if (previewed && !window.confirm("整批登记为待确认成果？不会直接计分。")) return;
    setBusy(true);
    try {
      if (!window.isSecureContext) throw new Error("请使用 HTTPS 或本机试用环境。");
      const body = new FormData();
      body.set("file",file);
      const result = await request<{count:number;saved:boolean}>(path,{method:"POST",query:{confirm:String(previewed)},body});
      setPreviewed(!result.saved);
      setStatus(result.count+" 条"+(result.saved?"已登记，等待全体指导教师确认":"通过校验，尚未保存"));
      if (result.saved) {form.reset(); setFile(undefined);}
    } catch (error) {
      setPreviewed(false);
      setStatus(error instanceof Error ? error.message : "操作失败，请核对登记记录。");
    } finally {setBusy(false);}
  }
  return <details className="mb-4 border-t border-line pt-4 text-sm">
    <summary className="cursor-pointer font-semibold">批量登记教师个人成果</summary>
    <p className="my-3">请用独立模板和虚构试用编号。禁止上传真实名单、部门报表或证件。每批最多 100 条，单条未通过则整批不保存。</p>
    <a className="underline" href={API_BASE+path} download>下载个人登记模板</a>
    <form onSubmit={submit} className="mt-3 space-y-3">
      <input type="file" accept=".xlsx" required disabled={busy} className={input} onChange={e=>{
        setFile(e.target.files?.[0]); setPreviewed(false); setStatus("");
      }}/>
      <button disabled={busy || !file} className="rounded-lg bg-brand p-3 text-white">{previewed?"确认登记":"检查文件"}</button>
      <p role="status">{status}</p>
    </form>
  </details>;
}
