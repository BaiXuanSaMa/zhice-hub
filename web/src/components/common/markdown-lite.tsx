import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * 轻量 Markdown 渲染（回答/综述用）：标题、粗体、行内代码、有序/无序列表、表格、引用。
 * 不引入第三方依赖，避免把整包 markdown 解析器打进首屏；不渲染 HTML（防 XSS）。
 */
export function MarkdownLite({ text, className }: { text: string; className?: string }) {
  return <div className={cn("space-y-2 text-sm leading-relaxed text-ink-soft", className)}>{renderBlocks(text)}</div>;
}

function renderBlocks(text: string): ReactNode[] {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let index = 0;
  let key = 0;

  while (index < lines.length) {
    const line = lines[index] ?? "";
    const trimmed = line.trim();

    if (!trimmed) {
      index += 1;
      continue;
    }

    // 表格：连续以 | 开头的行
    if (trimmed.startsWith("|") && trimmed.endsWith("|")) {
      const rows: string[][] = [];
      while (index < lines.length) {
        const current = (lines[index] ?? "").trim();
        if (!current.startsWith("|") || !current.endsWith("|")) break;
        const cells = current.slice(1, -1).split("|").map((cell) => cell.trim());
        if (!cells.every((cell) => /^:?-{2,}:?$/.test(cell))) rows.push(cells);
        index += 1;
      }
      const [header, ...body] = rows;
      if (header) {
        blocks.push(
          <div key={key++} className="overflow-x-auto rounded-lg border border-line">
            <table className="w-full border-collapse text-xs">
              <thead className="bg-surface-2/70">
                <tr>
                  {header.map((cell, cellIndex) => (
                    <th key={cellIndex} className="border-b border-line px-2 py-1.5 text-left font-medium text-ink">
                      {renderInline(cell)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {body.map((row, rowIndex) => (
                  <tr key={rowIndex} className="border-b border-line/60 last:border-0">
                    {row.map((cell, cellIndex) => (
                      <td key={cellIndex} className="px-2 py-1.5 text-ink-soft">
                        {renderInline(cell)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>,
        );
      }
      continue;
    }

    // 标题
    const heading = /^(#{1,4})\s+(.*)$/.exec(trimmed);
    if (heading) {
      const level = heading[1].length;
      const content = heading[2] ?? "";
      const size = level <= 2 ? "text-base" : "text-sm";
      blocks.push(
        <p key={key++} className={cn("mt-1 font-serif font-semibold text-ink", size)}>
          {renderInline(content)}
        </p>,
      );
      index += 1;
      continue;
    }

    // 引用
    if (trimmed.startsWith(">")) {
      blocks.push(
        <blockquote key={key++} className="border-l-2 border-teal/40 bg-teal-soft/40 px-3 py-1.5 text-xs text-ink-soft">
          {renderInline(trimmed.replace(/^>\s?/, ""))}
        </blockquote>,
      );
      index += 1;
      continue;
    }

    // 无序列表
    if (/^[-*]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (index < lines.length && /^[-*]\s+/.test((lines[index] ?? "").trim())) {
        items.push((lines[index] ?? "").trim().replace(/^[-*]\s+/, ""));
        index += 1;
      }
      blocks.push(
        <ul key={key++} className="list-disc space-y-0.5 pl-5 text-xs">
          {items.map((item, itemIndex) => (
            <li key={itemIndex}>{renderInline(item)}</li>
          ))}
        </ul>,
      );
      continue;
    }

    // 有序列表
    if (/^\d+[.、]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (index < lines.length && /^\d+[.、]\s+/.test((lines[index] ?? "").trim())) {
        items.push((lines[index] ?? "").trim().replace(/^\d+[.、]\s+/, ""));
        index += 1;
      }
      blocks.push(
        <ol key={key++} className="list-decimal space-y-0.5 pl-5 text-xs">
          {items.map((item, itemIndex) => (
            <li key={itemIndex}>{renderInline(item)}</li>
          ))}
        </ol>,
      );
      continue;
    }

    // 普通段落（连续非空行合并）
    const paragraph: string[] = [trimmed];
    index += 1;
    while (index < lines.length) {
      const next = (lines[index] ?? "").trim();
      if (!next || /^([-*]\s|\d+[.、]\s|#|\||>)/.test(next)) break;
      paragraph.push(next);
      index += 1;
    }
    blocks.push(
      <p key={key++} className="whitespace-pre-wrap text-sm leading-relaxed">
        {renderInline(paragraph.join("\n"))}
      </p>,
    );
  }

  return blocks;
}

function renderInline(text: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let key = 0;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) nodes.push(text.slice(lastIndex, match.index));
    const token = match[0];
    if (token.startsWith("**")) {
      nodes.push(
        <strong key={key++} className="font-semibold text-ink">
          {token.slice(2, -2)}
        </strong>,
      );
    } else {
      nodes.push(
        <code key={key++} className="rounded bg-surface-2 px-1 py-0.5 font-mono text-[11px] text-ink">
          {token.slice(1, -1)}
        </code>,
      );
    }
    lastIndex = match.index + token.length;
  }
  if (lastIndex < text.length) nodes.push(text.slice(lastIndex));
  return nodes;
}
