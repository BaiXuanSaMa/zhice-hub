import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { request } from "@/lib/api";

type Category = {
  number: number; title: string; module: string; table: string; pdf_pages: string | null;
  choices: {name: string; proof: string}[];
};

export function Catalog() {
  const [open, setOpen] = useState(false);
  const [term, setTerm] = useState("");
  const query = useQuery({
    queryKey: ["application-catalog"],
    queryFn: () => request<Category[]>("/student/catalog"),
    enabled: open, retry: false,
  });
  const matches = query.data?.filter(row =>
    [row.title, row.module, row.table, ...row.choices.flatMap(c=>[c.name,c.proof])].join(" ").toLowerCase().includes(term.trim().toLowerCase())
  );
  return <details onToggle={e=>setOpen(e.currentTarget.open)} className="my-4 rounded-xl border border-line bg-surface p-4">
    <summary className="cursor-pointer font-semibold">素拓申请目录与证明材料 · 47 类</summary>
    <p className="my-3 text-sm">选择适用的合成演示项目，同一成果只提交一次。</p>
    <input type="search" value={term} onChange={e=>setTerm(e.target.value)} aria-label="查找申请项目"
      placeholder="输入项目关键词，如志愿服务、雅思、专利" className="w-full rounded-lg border border-line bg-surface p-3"/>
    {query.isLoading && <p>正在读取目录…</p>}
    {query.isError && <button onClick={()=>void query.refetch()}>目录加载失败，点击重试</button>}
    {matches && <p className="py-2 text-sm">找到 {matches.length} 类</p>}
    <div className="max-h-96 overflow-auto">
      {matches?.map(row=><details key={row.number} className="border-t border-line py-3 text-sm">
        <summary className="cursor-pointer">{row.number}. {row.title} · {row.table}</summary>
        <p className="mt-2 text-muted">{row.module}{row.pdf_pages ? ` · PDF 第 ${row.pdf_pages} 页` : " · 合成材料示例"}</p>
        {row.choices.map(c=><div className="mt-2" key={c.name}><strong>{c.name}</strong><p>参考材料为{c.proof}</p></div>)}
      </details>)}
    </div>
  </details>;
}
