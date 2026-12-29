# -*- coding: utf-8 -*-
"""素拓条目解析：全项目唯一的"口语 → 规则条目 + 参数"入口。

为什么单独抽一层：

1. **条目清单必须全量**。规则库有 37 个条目，任何按条数截断的下发都会让
   "读书笔记""社会实践活动"这类条目对模型不可见，从而被就近归到别的条目上
   ——这就是"板块答错"的根源。
2. **学生端与教师端必须同一套映射**。同一篇核心刊物论文，学生自查按 4 分、
   老师初审按 5 分，是最难解释的 bug。
3. **拿不准就不要猜**。解析器返回候选条目，由上层给出"确认式追问"，
   而不是沉默地挑一个最像的。

对外接口：
    resolve_item(text, module="")   -> {item_id, score, matched_by, candidates}
    guess_calc(text)                -> {item_id, params, ...} | None
    missing_slots(item_id, params)  -> ["level", "award"] 这类必填槽位
    normalize_params(item_id, p)    -> (归一化后的参数, 提示列表)
    describe_item(item_id)          -> 给提示词用的一行结构化描述
    family_variants(item_id)        -> 同族档位（论文四档等），用于补全说明
"""
from __future__ import annotations

import difflib
import re

from tools import sutuo_tool

ITEMS: dict[str, dict] = sutuo_tool.ITEMS
MODULES: dict[str, dict] = sutuo_tool.MODULES

# 低于这个相似度视为"没匹配上"，交给候选澄清
MATCH_MIN = 0.42
ALIAS_SCORE = 1.0
NAME_SCORE = 0.8

# ---------------------------------------------------------------- 口语别名
# 一行一个条目；同一别名只允许出现一次（重复会被记录到 ALIAS_CONFLICTS，由
# scripts/check_rules.py 校验为 0）。长别名优先命中，所以"征文比赛"会先于"征文"。
SYNONYMS: list[tuple[tuple[str, ...], str]] = [
    # ---- 附件 1：学术科技与专业技能 ----
    (("中国国际大学生创新大赛", "互联网+", "互联网＋", "创新大赛", "创新创业大赛",
      "挑战杯", "大挑", "小挑", "职业规划大赛", "三大赛"), "academic_top_competition"),
    (("三大赛报名", "大赛报名", "成功报名", "报名系统"), "academic_top_registration"),
    (("高质量学科竞赛", "学科竞赛", "专业竞赛", "技能竞赛", "数学建模", "蓝桥杯",
      "程序设计竞赛", "电子设计"), "academic_discipline_high"),
    (("一般性学科竞赛", "其他学科类竞赛", "一般竞赛", "其他竞赛", "院赛", "校赛",
      "竞赛", "比赛", "大赛"), "academic_discipline_general"),
    (("科技展示", "成果展", "展示会", "成果交流"), "academic_expo"),
    (("参著", "出版著作", "专著"), "academic_book_author"),
    (("参编", "教材编写"), "academic_book_editor"),
    (("sci", "cssci", "三大索引", "三大检索"), "academic_paper_sci"),
    (("核心刊物", "核心期刊", "北大核心", "中文核心", "istp", "ei"),
     "academic_paper_core"),
    (("一般刊物", "普刊", "一般期刊", "地方性刊物"), "academic_paper_general"),
    (("内部刊物", "校刊", "校级刊物"), "academic_paper_internal"),
    (("会议论文", "学术会议录用", "被会议录用"), "academic_paper_conference"),
    (("大创", "结题", "结项", "科研项目结题", "创新训练计划"), "academic_project_finish"),
    (("参与科研", "科研参与", "参与教师科研", "教研立项"), "academic_research_participation"),
    (("学术报告主讲", "主讲人", "做报告"), "academic_lecture_speaker"),
    (("学术报告", "学术讲座", "听报告", "讲座", "听讲"), "academic_lecture_attendee"),
    (("知识产权", "软著", "软件著作权", "发明专利", "实用新型", "外观设计", "专利"),
     "academic_ip"),
    (("四级", "六级", "cet", "雅思", "托福", "日语", "韩语", "专四", "专八", "外语证书"),
     "academic_cert_language"),
    (("计算机等级", "软考", "程序员"), "academic_cert_computer"),
    (("职业资格", "技能证书", "培训证书", "驾驶证", "驾照"), "academic_cert_vocation"),
    # ---- 附件 2：文化艺术与体育竞技 ----
    (("文化艺术竞赛", "体育竞赛", "文艺比赛", "艺术比赛", "体育比赛", "运动会", "校运会",
      "比赛名次", "展演", "声乐", "舞蹈", "书法", "演讲比赛", "合唱", "朗诵", "器乐",
      "田径", "篮球", "足球", "歌咏"), "arts_competition"),
    (("其他文化艺术", "文艺竞赛", "征文比赛", "美术比赛", "书画比赛"), "arts_other_competition"),
    (("艺术团", "社团"), "arts_troupe"),
    (("文字作品", "发表文章", "征文", "报纸发表"), "arts_text_work"),
    (("视频", "短视频", "视觉作品视频"), "arts_visual_video"),
    (("摄影", "照片", "视觉作品照片"), "arts_visual_photo"),
    (("读书笔记", "读书体会", "读后感", "读书心得", "读书报告"), "arts_reading"),
    (("体测", "体质健康", "体质测试"), "arts_fitness"),
    # ---- 附件 3：社会实践与志愿服务 ----
    (("社会实践", "三下乡", "先进个人"), "practice_social_practice"),
    (("参军", "入伍", "退伍", "退役"), "practice_veteran"),
    (("志愿表彰", "优秀志愿者", "志愿服务先进"), "practice_volunteer_award"),
    (("非注册志愿", "其他志愿服务"), "practice_volunteer_nonreg"),
    (("注册志愿者", "志愿时长", "志愿汇", "志愿服务时长", "志愿", "义工", "公益"),
     "practice_volunteer"),
    (("献血", "造血干细胞"), "practice_blood"),
    (("主题活动", "团日活动", "主题班会", "集体活动"), "practice_theme_activity"),
    (("学生干部", "班干部", "班长", "团支书", "部长", "主席", "干事", "舍长", "班委",
      "委员", "学生会", "社团干部", "辅导员助理"), "practice_cadre"),
    (("创业", "网店", "实体店", "孵化基地", "入驻", "出孵"), "practice_business"),
]

# 论文四档：问"论文"时只给一档会误导，需要把同族档位一并说明
_PAPER_FAMILY = [
    "academic_paper_sci",
    "academic_paper_core",
    "academic_paper_general",
    "academic_paper_internal",
    "academic_paper_conference",
]

_ALIAS_INDEX: dict[str, str] = {}
ALIAS_CONFLICTS: list[tuple[str, str, str]] = []


def _build_alias_index() -> None:
    index: dict[str, str] = {}
    for words, item_id in SYNONYMS:
        if item_id not in ITEMS:
            raise ValueError("别名表引用了不存在的条目：" + item_id)
        for word in words:
            key = word.strip().lower()
            if not key:
                continue
            if key in index and index[key] != item_id:
                ALIAS_CONFLICTS.append((key, index[key], item_id))
                continue
            index[key] = item_id
    _ALIAS_INDEX.update(index)


_build_alias_index()


# ---------------------------------------------------------------- 基础工具

def _clean(text: str) -> str:
    return re.sub(r"[\s（）()、，,。·“”\"'／/；;：:！!？?]", "", str(text or "")).lower()


def _bigrams(text: str) -> set[str]:
    t = _clean(text)
    if len(t) < 2:
        return {t} if t else set()
    return {t[i:i + 2] for i in range(len(t) - 1)}


def name_coverage(query: str, name: str) -> float:
    """条目名被问句覆盖的比例：长问句里只问了一个条目时也能命中。"""
    core = re.split(r"[（(]", name or "")[0].strip()
    qb = _bigrams(query)
    if not qb:
        return 0.0
    best = 0.0
    for target in {core, name}:
        cb = _bigrams(target)
        if cb:
            best = max(best, len(qb & cb) / len(cb))
    return best


def _similarity(query: str, name: str) -> float:
    core = re.split(r"[（(]", name or "")[0].strip()
    base = max(
        difflib.SequenceMatcher(None, _clean(query), _clean(core)).ratio(),
        difflib.SequenceMatcher(None, _clean(query), _clean(name)).ratio(),
    )
    return round(base * 0.5 + name_coverage(query, name) * 0.5, 4)


def item_name(item_id: str) -> str:
    return (ITEMS.get(item_id) or {}).get("name", item_id)


# ---------------------------------------------------------------- 条目解析

def resolve_item(text: str, module: str = "") -> dict:
    """把一句自然语言落到一个素拓条目上。

    返回 {item_id, score, matched_by, candidates}；没把握时 item_id 为空，
    candidates 给出前 3 个候选，供上层反问"你是想说哪一个"。

    candidates 统一为 [(score, item_id)]（分数在前、条目 id 在后），别名命中与
    相似度命中的结构保持一致，上层按同一顺序解包即可。
    """
    query = str(text or "").strip()
    if not query:
        return {"item_id": "", "score": 0.0, "matched_by": "", "candidates": []}
    low = query.lower()

    best_id, best_alias = "", ""
    for alias, item_id in _ALIAS_INDEX.items():
        if alias not in low:
            continue
        if module and ITEMS[item_id]["module"] != module:
            continue
        if len(alias) > len(best_alias):
            best_id, best_alias = item_id, alias
    if best_id:
        return {
            "item_id": best_id,
            "score": ALIAS_SCORE,
            "matched_by": "别名：" + best_alias,
            "candidates": [(ALIAS_SCORE, best_id)],
        }

    ranked: list[tuple[float, str]] = []
    for item_id, item in ITEMS.items():
        if module and item["module"] != module:
            continue
        ranked.append((_similarity(query, item.get("name", "")), item_id))
    ranked.sort(reverse=True)
    top = ranked[0][0] if ranked else 0.0
    if top >= MATCH_MIN:
        return {
            "item_id": ranked[0][1],
            "score": top,
            "matched_by": "条目名相似度",
            "candidates": ranked[:3],
        }
    return {"item_id": "", "score": top, "matched_by": "", "candidates": ranked[:3]}


def candidates_text(candidates: list[tuple[float, str]], limit: int = 3) -> str:
    """把候选条目渲染成一句话，给澄清追问用。"""
    rows = []
    for score, item_id in candidates[:limit]:
        item = ITEMS.get(item_id) or {}
        rows.append("「" + item.get("name", item_id) + "」")
    return "、".join(rows)


def candidates_family(candidates: list[tuple[float, str]]) -> list[dict]:
    """候选里只要有一个属于论文族，就把四档一起列出来，避免只给一档。"""
    for _score, item_id in candidates or []:
        if item_id in _PAPER_FAMILY:
            return family_variants(item_id)
    return []


def family_variants(item_id: str) -> list[dict]:
    """论文/著作类同族档位：只答一档会误导，要把其他档位一起列出来。"""
    if item_id not in _PAPER_FAMILY:
        return []
    rows = []
    for other in _PAPER_FAMILY:
        item = ITEMS.get(other) or {}
        table = item.get("table") or {}
        base = next(iter(table.values()), None) if table else None
        rows.append({
            "item_id": other,
            "name": item.get("name", other),
            "first_author": base,
            "selected": other == item_id,
        })
    return rows


# ---------------------------------------------------------------- 参数抽取

# 级别词表：**单字别名一律改成上下文正则**。
#
# 旧实现把"省/校/院/市"当成无条件的级别信号，于是：
#   "校园活动加多少分"  -> 误判校级（"校"命中了"校园"）；
#   "读书笔记被学校挂网" -> 误判校级（"校"命中了"学校"）；
#   "广东省赛区比赛二等奖" -> 误判地理区级（"赛区"被当成大区级，实际是省级赛）。
# 误判级别会直接改变分值（校级三等奖 0.8 vs 省级三等奖 1.5），是实打实的算错钱。
# 现在只有"级别/单位"的完整语境才计入：校 后面必须跟 级/赛/内/外 且不是"校园"。
_LEVEL_PATTERNS: list[tuple[str, "re.Pattern[str]"]] = [
    ("国家（际）级", re.compile(r"国家[（(]际[）)]级|国际级|国际")),
    ("国家级", re.compile(r"国家级|国赛|全国")),
    # 地理区级＝大区级（华南赛区这类），必须能认出"哪个大区"，
    # 单独的"赛区"不算——"广东省赛区"是省级赛场，不是大区级。
    ("地理区级", re.compile(
        r"地理区级|大区|(?:华南|华东|华北|华中|西南|西北|东北|中南|港澳台)"
        r"(?:赛区|地区|区域|分赛区)"
    )),
    ("省（部）级", re.compile(r"省[（(]部[）)]级|省部级")),
    # 单个"省"要排除"省区/省份"这类非级别用法
    ("省级", re.compile(r"省级|省赛|省(?!区|份)")),
    ("市厅级", re.compile(r"市厅级|厅级")),
    ("市级", re.compile(r"市级|市赛|本市")),
    # "校"排除"校园/学校/校车"等；"院"只认 院级/院赛/学院，不认单个"院"
    ("校级", re.compile(r"校级|校赛|本校|校[内外](?!园)")),
    ("院级", re.compile(r"院级|院赛|学院")),
]

_AWARD_WORDS: list[tuple[str, list[str]]] = [
    ("特等奖", ["特等奖", "特等"]),
    ("一等奖", ["一等奖", "金奖", "第一名", "第1名", "冠军"]),
    ("二等奖", ["二等奖", "银奖", "第二名", "第2名", "亚军"]),
    ("三等奖", ["三等奖", "铜奖", "第三名", "第3名", "季军"]),
    ("第四顺位奖", ["第四顺位", "第四名", "第4名", "四等奖"]),
    ("第五顺位奖", ["第五顺位", "第五名", "第5名"]),
    ("优秀奖", ["优秀奖", "第六顺位", "第七顺位", "第八顺位", "其它奖", "其他奖",
              "入围奖"]),
    ("参加者", ["参加了", "参加", "参与", "参赛"]),
]

_ROLE_WORDS: list[tuple[str, list[str]]] = [
    ("负责人", ["负责人", "队长", "组长", "项目负责人", "第一负责人"]),
    ("核心成员", ["核心成员", "主要成员", "骨干", "核心"]),
    ("一般成员", ["一般成员", "普通成员", "团队成员", "队员", "组员"]),
]

# 部分条目的档位名和口语差得远，单独补一层（顺序敏感：先长后短）
_OPTION_ALIASES: dict[str, list[tuple[list[str], str]]] = {
    "academic_cert_language": [
        (["专业四级", "专四"], "英语专业四级 合格以上"),
        (["专业八级", "专八"], "英语专业八级 合格以上"),
        (["四级", "cet-4", "cet4"], "CET-4 合格以上"),
        (["六级", "cet-6", "cet6"], "CET-6 合格以上"),
        (["雅思"], "雅思 6 分"),
        (["托福"], "托福 60-78 分"),
    ],
    "academic_ip": [
        (["软著", "软件著作权"], "计算机软件著作权登记"),
        (["实用新型"], "实用新型授权"),
        (["外观设计"], "外观设计授权"),
        (["pct"], "PCT 检索报告"),
    ],
    "arts_fitness": [
        (["一等奖", "90"], "一等奖（90 分及以上）"),
        (["二等奖", "80"], "二等奖（80-90 分）"),
        (["优秀奖", "75"], "优秀奖（75-80 分）"),
        (["合格", "60"], "合格（60-75 分）"),
    ],
}

_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

_RANK_RE = re.compile(r"第\s*([一二三四五六七八九十两\d]+)\s*(?:作者|位|名|发明人|完成人)")
_RANK_SHORT_RE = re.compile(r"([一二三四五六七八九十两\d])\s*作\b")


def _cn_to_int(text: str) -> int | None:
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if text == "十":
        return 10
    if "十" in text:
        left, _, right = text.partition("十")
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    return _CN_DIGITS.get(text)


def _find_quantity(query: str, units: list[str]) -> float | None:
    unit_re = "|".join(re.escape(u) for u in units)
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:个)?\s*(?:" + unit_re + ")", query)
    if match:
        return float(match.group(1))
    for cn in ["十", "一", "二", "两", "三", "四", "五", "六", "七", "八", "九"]:
        match = re.search(r"([" + cn + r"十两三四五六七八九]+)\s*(?:个)?\s*(?:" + unit_re + ")", query)
        if match:
            value = _cn_to_int(match.group(1))
            if value:
                return float(value)
    return None


def extract_level(text: str) -> str:
    """从口语里抽级别；只认完整语境，单字（校/省/院/市）不作为级别信号。"""
    raw = str(text or "")
    if not raw:
        return ""
    for level, pattern in _LEVEL_PATTERNS:
        if pattern.search(raw):
            return level
    return ""


def extract_award(text: str) -> str:
    for award, words in _AWARD_WORDS:
        if any(w in text for w in words):
            return award
    return ""


def extract_role(text: str) -> str:
    for role, words in _ROLE_WORDS:
        if any(w in text for w in words):
            return role
    return ""


def has_slot_words(text: str) -> bool:
    """这句话是不是在补"级别/奖项/角色/时长"这类槽位（多轮追问时用）。"""
    low = str(text or "")
    if extract_level(low) or extract_award(low) or extract_role(low):
        return True
    return bool(_find_quantity(low, ["小时", "课时", "次", "篇"]))


def extract_rank(text: str) -> int | None:
    match = _RANK_RE.search(text)
    if match:
        value = _cn_to_int(match.group(1))
        if value:
            return value
    if "第一作者" in text or "一作" in text:
        return 1
    match = re.search(r"第\s*([一二三四五六\d]+)\s*作者", text)
    if match:
        return _cn_to_int(match.group(1))
    return None


def canonical_level(item: dict, level: str) -> str:
    """把"国际级/国家级"这类说法落到该条目自己的级别键上。"""
    if not level:
        return ""
    table = item.get("matrix") or {}
    key = sutuo_tool._match_key(table, level)
    if key:
        return key
    alias = {"国际级": ["国家（际）级", "国家级"], "国家级": ["国家（际）级"]}.get(level, [])
    for alt in alias:
        key = sutuo_tool._match_key(table, alt)
        if key:
            return key
    return level


def canonical_award(item: dict, level: str, award: str) -> str:
    if not award:
        return ""
    table = (item.get("matrix") or {}).get(level) or item.get("table") or {}
    return sutuo_tool._match_key(table, sutuo_tool._norm_award(table, award)) or award


def _cadre_grade(text: str) -> str | None:
    """职务 → 校级A~G / 院级A~E；**认不出就返回 None**。

    旧实现在认不出职务层级时默认"院级C"（0.6 分），等于给学生编了一个职务：
    "我是学生干部"这句话会直接算出 0.6 分，而真实情况可能是校级 A（1.5 分）或
    根本没任职。职务档位直接决定分值，必须让学生确认，不能猜。
    """
    scope = "校级" if any(w in text for w in ("校学生会", "校级", "校团委", "社长", "会长")) else "院级"
    if "主席" in text:
        return scope + "A"
    if "副主席" in text:
        return scope + "B"
    if any(w in text for w in ("班长", "团支书", "部长", "班主任助理", "党支部书记")):
        return scope + "C"
    if any(w in text for w in ("副部长", "班委", "委员")):
        return scope + "D"
    if any(w in text for w in ("干事", "舍长")):
        return scope + "E"
    return None


def _guess_cadre_params(text: str, params: dict) -> None:
    """学生干部条目的参数抽取：**只填能确定的槽位**，其余交给必填追问。

    旧实现给 appraisal 默认"称职"、给 grade 默认"院级C"，两个猜测叠加的效果是
    "我是班干部"就能算出 0.6 分——分值和考核结论都是系统编的。
    现在 grade / appraisal 都进 required_slots，缺了就追问。
    """
    grade = _cadre_grade(text)
    if grade:
        params["grade"] = grade
    if "优秀" in text:
        params["appraisal"] = "优秀"
    elif "不称职" in text or "不合格" in text:
        params["appraisal"] = "不称职"
    elif "称职" in text or "合格" in text:
        params["appraisal"] = "称职"
    # 没提考核结果就不填：不要替学生把"称职"填上
    if any(w in text for w in ("不满一年", "未满一年", "不满一学年", "半年")):
        params["full_year"] = False


def _key_core(key: str) -> str:
    return re.split(r"[（(]", key)[0].strip()


def pick_option(item_id: str, text: str) -> str:
    """在条目的档位表里挑一项。

    规则表里的档位名是制度原文写法（"合格（60-75 分）""校级·先进个人"），
    学生口语是"体测合格""校级先进个人"，所以要按"完整键 → 核心词 → 段 → 别名"
    逐级放宽；同分多解时不猜，返回空让上层追问。
    """
    item = ITEMS.get(item_id) or {}
    table = item.get("table") or {}
    if not table:
        return ""
    low = str(text or "").lower()

    # 1) 完整档位名直接出现
    exact = [k for k in table if k and k.lower() in low]
    if exact:
        return max(exact, key=len)

    # 2) 别名表
    for words, key in _OPTION_ALIASES.get(item_id, []):
        if key not in table:
            continue
        if any(w in low for w in words):
            return key

    # 3) 核心词 / 分段同时命中
    scored: list[tuple[int, str]] = []
    for key in table:
        core = _key_core(key)
        segments = [s for s in re.split(r"[·・/]", core) if s]
        if core and core in low:
            scored.append((len(core), key))
            continue
        if len(segments) > 1 and all(s in low for s in segments):
            scored.append((sum(len(s) for s in segments), key))
            continue
        if len(core) >= 4 and core[:4] in low:
            scored.append((4, key))
    if scored:
        scored.sort(reverse=True)
        if len(scored) == 1 or scored[0][0] > scored[1][0]:
            return scored[0][1]
    return ""


def extract_params(text: str, item_id: str) -> dict:
    """按条目类型抽参数。缺失的槽位不要瞎填，交给 missing_slots 追问。"""
    item = ITEMS.get(item_id) or {}
    kind = item.get("type")
    params: dict = {}

    level = extract_level(text)
    award = extract_award(text)
    if level:
        params["level"] = canonical_level(item, level)
    if award:
        params["award"] = canonical_award(item, params.get("level", ""), award)

    hours = _find_quantity(text, ["小时", "课时", "学时"])
    if hours is not None:
        params["hours"] = hours
    times = _find_quantity(text, ["次", "篇", "场", "回"])
    if times is not None:
        params["times"] = times

    rank = extract_rank(text)
    if rank is not None:
        params["rank"] = rank

    role = extract_role(text)
    if role and item.get("team"):
        params["role"] = role

    if kind == "cadre":
        _guess_cadre_params(text, params)

    if kind == "option" and "option" not in params:
        option = pick_option(item_id, text)
        if option:
            params["option"] = option

    if item_id == "practice_blood":
        if any(w in text for w in ("造血干细胞捐献", "捐献干细胞")):
            params["option"] = "造血干细胞捐献者"
        elif any(w in text for w in ("干细胞留样", "留样入库", "干细胞采血")):
            params["option"] = "造血干细胞采血留样入库者"
        else:
            params["option"] = "义务献血者"

    if item_id == "arts_reading":
        params["option"] = "学校采用挂网" if ("挂网" in text or "学校采用" in text) else "评定合格"

    if item_id == "arts_troupe":
        params["option"] = "优秀" if "优秀" in text else "合格"

    # 分值表缺档切换（校级/院级 -> 其他类竞赛等）**不再由本函数决定**：
    # 旧实现在这里写死 arts_competition -> arts_other_competition，而教师端
    # teacher/review.py 另有一份只覆盖学科竞赛的 _MATRIX_FALLBACK，两边口径不一致，
    # 同一份申报会出现"学生自查能算、老师初审说认不出"。
    # 现在唯一入口是 tools/sutuo_tool.MATRIX_FALLBACK（calc_item 内部自动切换，
    # 并在返回值的 switched_from 里说明），本函数只负责抽参数。
    return params


def guess_calc(text: str, module: str = "") -> dict | None:
    """一句话 → {item_id, params, ...}；识别不出条目时返回 None。"""
    query = str(text or "").strip()
    if not query:
        return None
    match = resolve_item(query, module)
    item_id = match["item_id"]
    if not item_id:
        return None
    params = extract_params(query, item_id)
    # 体艺竞赛按名次计分，口语"一等奖"要换成"第N名"
    if item_id == "arts_competition":
        rank_map = {"特等奖": "第1名", "一等奖": "第1名", "第一顺位奖": "第1名",
                    "二等奖": "第2名", "第二顺位奖": "第2名",
                    "三等奖": "第3名", "第三顺位奖": "第3名",
                    "第四顺位奖": "第4名", "优秀奖": "第8名"}
        award = params.get("award", "")
        if award in rank_map:
            params["award"] = rank_map[award]

    result = {
        "item_id": item_id,
        "params": params,
        "score": match["score"],
        "matched_by": match["matched_by"],
        "candidates": match["candidates"],
    }
    missing = missing_slots(item_id, params)
    result["missing"] = missing
    return result


# ---------------------------------------------------------------- 槽位校验

def required_slots(item_id: str) -> list[str]:
    item = ITEMS.get(item_id) or {}
    kind = item.get("type")
    if kind == "matrix":
        return ["level", "award"]
    if kind == "rank":
        return ["rank"]
    if kind == "cadre":
        return ["grade", "appraisal"]
    if kind == "per_hours":
        return ["hours"]
    if kind == "tier":
        return ["hours"]
    if kind == "option":
        return ["option"]
    return []


def missing_slots(item_id: str, params: dict | None) -> list[str]:
    params = params or {}
    missing = []
    for slot in required_slots(item_id):
        value = params.get(slot)
        if value in (None, ""):
            missing.append(slot)
    # 团队赛没有角色时不算"缺参数"，但要在回答里提示系数
    return missing


_SLOT_LABEL = {
    "level": "级别（国家级/省级/校级/院级…）",
    "award": "奖项（特等奖/一等奖/二等奖/三等奖/优秀奖…）",
    "rank": "作者排名（第 1 作者填 1）",
    "grade": "职务档位（校级A~G / 院级A~E）",
    "appraisal": "考核结果（优秀/称职/不称职）",
    "hours": "时长（小时）",
    "option": "档位",
}

_SLOT_OPTIONS = {
    "level": "国家级、省级、校级、院级",
    "award": "特等奖、一等奖、二等奖、三等奖、优秀奖",
    "rank": "1~6",
    "grade": "校级A~G、院级A~E",
    "appraisal": "优秀、称职、不称职",
    "hours": "数字",
    "option": "见条目说明",
}


def slot_question(item_id: str, missing: list[str], text: str = "") -> str:
    item = ITEMS.get(item_id) or {}
    parts = []
    for slot in missing:
        parts.append("「" + _SLOT_LABEL.get(slot, slot) + "」")
    head = "要算「" + item.get("name", item_id) + "」，还需要你补充：" + "、".join(parts) + "。"
    if "level" in missing:
        head += "\n例如：" + item.get("name", "") + "（省级，二等奖）。"
    if "rank" in missing:
        head += (
            "\n作者排名按合作成果 1/N 折算，第 1 位按原分值计"
            "（最多认定前 " + _num(sutuo_tool.SHARE.get("max_rank")) + " 名，折算后不低于 "
            + _num(sutuo_tool.SHARE.get("floor")) + " 分）。"
        )
    if "hours" in missing:
        # 计量口径从规则库读，不在追问文案里写死"每 3 小时 0.2 分"
        volunteer = sutuo_tool.ITEMS.get("practice_volunteer") or {}
        head += (
            "\n志愿服务按每 " + _num(volunteer.get("hours_per_unit")) + " 小时 "
            + _num(volunteer.get("credits_per_unit")) + " 学分折算，不足一个计量单位的部分不计。"
        )
    return head


def normalize_params(item_id: str, params: dict | None) -> tuple[dict, list[str]]:
    """把模型/前端给来的参数归一化到该条目的合法枚举上。"""
    item = ITEMS.get(item_id) or {}
    params = dict(params or {})
    notes: list[str] = []
    if "level" in params:
        raw = params["level"]
        fixed = canonical_level(item, str(raw))
        if fixed != raw:
            notes.append("级别「" + str(raw) + "」已归一为「" + fixed + "」")
        params["level"] = fixed
    if "award" in params:
        raw = params["award"]
        fixed = canonical_award(item, str(params.get("level", "")), str(raw))
        if fixed != raw:
            notes.append("奖项「" + str(raw) + "」已归一为「" + fixed + "」")
        params["award"] = fixed
    if "role" in params:
        role = extract_role(str(params["role"])) or str(params["role"])
        if role not in ("负责人", "核心成员", "一般成员"):
            notes.append("团队角色「" + str(params["role"]) + "」不在可选范围内")
        params["role"] = role
    if "rank" in params:
        try:
            params["rank"] = int(params["rank"])
        except (TypeError, ValueError):
            notes.append("作者排名需填数字，已忽略")
            params.pop("rank")
    return params, notes


def describe_item(item_id: str, max_options: int = 10) -> str:
    """一行结构化描述，供提示词与 /catalog 使用。"""
    item = ITEMS.get(item_id) or {}
    kind = item.get("type")
    slots = required_slots(item_id)
    parts = [item_id, item.get("name", ""), "type=" + str(kind)]
    if slots:
        parts.append("必填=" + "/".join(slots))
    if kind == "matrix":
        matrix = item.get("matrix") or {}
        cells = []
        for level, awards in matrix.items():
            joined = "/".join(a + _num(v) for a, v in list(awards.items())[:max_options])
            cells.append(level + "(" + joined + ")")
        parts.append("分值=" + "；".join(cells))
    elif kind in ("level", "option"):
        table = item.get("table") or {}
        pairs = [k + "=" + _num(v) for k, v in list(table.items())[:max_options]]
        parts.append("选项=" + "/".join(pairs))
    elif kind == "rank":
        table = item.get("table") or {}
        first = next(iter(table.items()), ("第一作者", 0))
        parts.append("基准=" + str(first[0]) + "=" + _num(first[1]) + "，按 1/N 折算，封顶 " + _num(item.get("cap")))
    elif kind == "cadre":
        parts.append("选项=" + "/".join(list((item.get("tiers") or {}).keys())[:max_options]) +
                     "；考核=优秀/称职/不称职")
    elif kind == "per_hours":
        parts.append("计量=每" + _num(item.get("hours_per_unit")) + "小时" +
                     _num(item.get("credits_per_unit")) + "分")
    elif kind == "per_time":
        parts.append("计量=每次" + _num(item.get("credits_per_time")) + "分")
    elif kind == "tier":
        parts.append("计量=按档位，需 hours")
    # 团队系数与作者折算**从规则库读值**，不在提示词里写"1/0.75/0.5""1/N 最多 6 人"这类
    # 硬编码：规则一改（比如系数调成 0.8），模型仍会照着旧数字回答，而且没人会发现。
    if item.get("team"):
        team = sutuo_tool.TEAM
        parts.append(
            "团队系数=负责人" + _num(team.get("负责人"))
            + "/核心成员" + _num(team.get("核心成员"))
            + "/一般成员" + _num(team.get("一般成员"))
            + ("，校级及以上保底 " + _num(team.get("floor")) + " 分" if team.get("floor") else "")
        )
    if item.get("share"):
        share = sutuo_tool.SHARE
        parts.append(
            "作者折算=1/N，最多" + _num(share.get("max_rank")) + "人，下限" + _num(share.get("floor"))
        )
    if item.get("cap") is not None:
        parts.append("封顶=" + _num(item.get("cap")))
    return "｜".join(str(p) for p in parts if p not in (None, "", "None"))


def _num(value) -> str:
    try:
        return ("%g" % float(value))
    except (TypeError, ValueError):
        return "—"


def slot_label(slot: str) -> str:
    return _SLOT_LABEL.get(slot, slot)


def options_text(item_id: str, limit: int = 12) -> str:
    """把某个条目的可选档位渲染成一句人话，用于追问与答案补全。"""
    item = ITEMS.get(item_id) or {}
    kind = item.get("type")
    if kind == "matrix":
        rows = []
        for level, awards in (item.get("matrix") or {}).items():
            rows.append(level + "（" + "、".join(a + _num(v) for a, v in list(awards.items())[:limit]) + "）")
        return "；".join(rows)
    if kind in ("level", "option"):
        table = item.get("table") or {}
        return "、".join(k + " " + _num(v) + " 分" for k, v in list(table.items())[:limit])
    if kind == "rank":
        return "第 1~6 作者（第 N 位按 1/N 折算，最多认定 6 人）"
    if kind == "cadre":
        return "校级A~G / 院级A~E 共 12 档，每档分优秀、称职两档"
    if kind == "per_hours":
        return "小时数（每 " + _num(item.get("hours_per_unit")) + " 小时 " + _num(item.get("credits_per_unit")) + " 分）"
    if kind == "per_time":
        return "次数（每次 " + _num(item.get("credits_per_time")) + " 分）"
    if kind == "tier":
        return "数量（" + str(item.get("unit", "")) + "）"
    return "见制度原文"
