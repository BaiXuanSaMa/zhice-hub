# -*- coding: utf-8 -*-
"""多文件综述：把教师上传的若干份材料合并成一份结构化综述。

两条路径：
- 在线：把各文件要点交给大模型归纳，输出章节化综述（更像人写的）；
- 离线：按"文件基本信息 + 关键句抽取"模板拼装，保证没有 Key 也能出结果。

无论哪条路径，引用的数据都来自原文抽取，不让模型编造数字。
"""
from __future__ import annotations

import re

from agent import llm as llm_client
from config.settings import llm_available

MAX_CONTEXT_CHARS = 12000  # 送进模型的总字数上限，超出按文件比例截断

_SENT_SPLIT = re.compile(r"[。！？；\n]+")
_NUM_HINT = re.compile(r"\d+(?:\.\d+)?\s*(?:%|万|亿|人|项|个|分|门|篇|次|小时|元|学分)?")


def _keywords(text: str, top: int = 8) -> list[str]:
    """极简关键词：按 2~4 字高频片段，过滤虚词。"""
    stop = {"我们", "他们", "可以", "进行", "工作", "以及", "通过", "对于", "这个",
            "并且", "如果", "因为", "所以", "但是", "或者", "其中", "根据", "关于"}
    freq: dict[str, int] = {}
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", text or ""):
        for size in (4, 3, 2):
            for i in range(len(run) - size + 1):
                token = run[i:i + size]
                if token in stop:
                    continue
                freq[token] = freq.get(token, 0) + 1
    ranked = sorted(freq.items(), key=lambda kv: (-kv[1], -len(kv[0])))
    picked: list[str] = []
    for token, count in ranked:
        if count < 2:
            break
        if any(token in p or p in token for p in picked):
            continue
        picked.append(token)
        if len(picked) >= top:
            break
    return picked


def _key_sentences(text: str, limit: int = 5) -> list[str]:
    """挑"带数字或结论词"的句子作为要点。"""
    marks = ("总计", "共计", "累计", "达到", "同比", "完成", "目标", "计划",
             "重点", "主要", "建议", "结论", "学分", "人数", "比例")
    out: list[str] = []
    for sent in _SENT_SPLIT.split(text or ""):
        sent = sent.strip()
        if len(sent) < 12 or len(sent) > 120:
            continue
        score = (2 if _NUM_HINT.search(sent) else 0) + sum(1 for m in marks if m in sent)
        if score:
            out.append((score, sent))
    out.sort(key=lambda x: -x[0])
    seen, picked = set(), []
    for _, sent in out:
        if sent in seen:
            continue
        seen.add(sent)
        picked.append(sent)
        if len(picked) >= limit:
            break
    return picked


def _trim(files: list[dict]) -> list[dict]:
    """按比例压缩各文件正文，保证总量不超模型上下文。"""
    ok = [f for f in files if f.get("ok")]
    if not ok:
        return []
    budget = max(800, MAX_CONTEXT_CHARS // len(ok))
    return [{**f, "text": f["text"][:budget]} for f in ok]


def outline(paths: list[dict]) -> dict:
    """离线模板综述：给出每份文件的规模、关键词、关键句，并汇总可对比的要点。"""
    ok = [f for f in paths if f.get("ok")]
    failed = [f for f in paths if not f.get("ok")]
    sections = []
    for f in ok:
        sections.append({
            "name": f["name"],
            "ext": f["ext"],
            "chars": f.get("chars") or len(f.get("text", "")),
            "keywords": _keywords(f.get("text", "")),
            "points": _key_sentences(f.get("text", "")),
        })
    all_text = "\n".join(f.get("text", "") for f in ok)
    return {
        "files": sections,
        "failed": [{"name": f["name"], "error": f.get("error", "")} for f in failed],
        "overall_keywords": _keywords(all_text, top=12),
        "total_chars": sum(s["chars"] for s in sections),
    }


def _prompt(paths: list[dict], title: str, extra: str) -> list[dict]:
    blocks = []
    for i, f in enumerate(_trim(paths), 1):
        blocks.append(f"【材料{i}】{f['name']}\n{f['text']}")
    material = "\n\n".join(blocks)
    system = (
        "你是一名高校教学管理秘书，负责把多份材料整理成一份结构清晰、可直接提交的中文综述。"
        "要求：1) 只使用材料中出现的事实与数据，缺的地方写“材料未提及”，不得推测；"
        "2) 用 Markdown 输出，含一二三级标题、必要的小结；3) 保留原文中的关键数字和条款编号；"
        "4) 不同材料之间如有冲突，单列一节说明差异；5) 不要输出与任务无关的客套话。"
    )
    user = (
        f"综述主题：{title}\n"
        f"{('补充要求：' + extra) if extra else ''}\n\n"
        f"请据此撰写综述。以下是材料原文：\n\n{material}"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def generate(files: list[dict], title: str = "材料综述", extra: str = "") -> dict:
    """生成综述：在线用模型，离线用模板。返回 {text, used_llm, stats, outline}。"""
    shape = outline(files)
    ok = [f for f in files if f.get("ok")]
    if not ok:
        return {
            "text": "没有可解析的材料，请检查上传的文件是否为可复制文字（扫描件需先 OCR）。",
            "used_llm": False,
            "outline": shape,
            "error": "无可解析材料",
        }
    if llm_available():
        reply = llm_client.chat(_prompt(files, title, extra), temperature=0.3)
        if reply:
            return {"text": reply.strip(), "used_llm": True, "outline": shape, "error": ""}
        err = llm_client.last_error() or "模型未返回内容"
    else:
        err = ""
    return {"text": _fallback_text(shape, title, extra), "used_llm": False,
            "outline": shape, "error": err}


def _fallback_text(shape: dict, title: str, extra: str) -> str:
    lines = [f"# {title}", ""]
    if extra:
        lines += [f"> 编写要求：{extra}", ""]
    lines += [
        f"本综述依据 {len(shape['files'])} 份材料整理，"
        f"合计有效文字约 {shape['total_chars']:,} 字符。",
        "",
        "## 一、材料清单",
        "",
        "| 序号 | 文件名 | 类型 | 字数 |",
        "| --- | --- | --- | --- |",
    ]
    for i, f in enumerate(shape["files"], 1):
        lines.append(f"| {i} | {f['name']} | {f['ext'] or '—'} | {f['chars']:,} |")
    if shape["failed"]:
        lines += ["", "以下文件未能解析："]
        lines += [f"- {f['name']}：{f['error']}" for f in shape["failed"]]

    lines += ["", "## 二、各材料要点", ""]
    for i, f in enumerate(shape["files"], 1):
        lines += [f"### （{i}）{f['name']}", ""]
        if f["keywords"]:
            lines.append("**高频主题词**：" + "、".join(f["keywords"]))
            lines.append("")
        if f["points"]:
            lines += [f"- {p}" for p in f["points"]]
        else:
            lines.append("- 材料以叙述性内容为主，未提取到含数字或结论的关键句。")
        lines.append("")

    lines += ["## 三、综合要点", ""]
    if shape["overall_keywords"]:
        lines.append("**跨材料共同主题**：" + "、".join(shape["overall_keywords"]))
        lines.append("")
    lines += [
        "以上要点均直接摘自材料原文，未作改写。需要生成带结论的完整综述时，"
        "可在配置大模型密钥后重新生成。",
    ]
    return "\n".join(lines)


def to_markdown_file(text: str, title: str) -> tuple[str, bytes, str]:
    """把综述包装成可下载文件，返回 (文件名, 字节, MIME)。"""
    safe = re.sub(r'[\\/:*?"<>|]+', "_", title).strip() or "综述"
    return f"{safe}.md", text.encode("utf-8"), "text/markdown"