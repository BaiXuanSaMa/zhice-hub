"""2026 职能部门报送。与个人分值审批隔离，生成文件时不携带源工作簿。"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO
from pathlib import Path
import re
from datetime import timedelta, timezone

from openpyxl import Workbook, load_workbook

YEAR = 2026
DEADLINE = datetime(2026, 12, 25, 17, tzinfo=timezone(timedelta(hours=8)))
# 联系函编号 -> 责任单位、成果类别、表头行数、识别锚点
FORMS = {
    "1-1": ("双创", "中国国际大学生创新大赛", 1, "J1"),
    "1-2": ("双创", "高级别学科专业竞赛", 2, "Y1"),
    "1-3": ("双创", "国家级、省级大创结题", 1, "J1"),
    "1-4": ("双创", "青年红色筑梦之旅", 1, "E1"),
    "1-5": ("双创", "一般性学科竞赛", 2, "AB1"),
    "1-6": ("双创", "校级大创结题", 1, "J1"),
    "2-1": ("团委", "小挑、专项赛", 1, "K1"),
    "2-2": ("团委", "体育、艺术类竞赛", 2, "AL1"),
    "2-3": ("团委", "攀登计划结题", 1, "G1"),
    "2-4": ("团委、学工", "社会实践、志愿服务及学生组织", 1, "I1"),
    "2-5": ("教务", "高级别学科专业竞赛", 2, "Y1"),
    "2-6": ("教务", "一般性学科竞赛", 2, "AB1"),
}


def identify(path: Path, *, content=None) -> str:
    """只读本地参考模板。不可用于自动发布或识别用户身份。"""
    if path.suffix.lower() == ".xls":
        if path.name.startswith("附件1-表格3") and "大创" in path.name:
            return "1-3:旧版待转换"
        raise ValueError("旧格式需核对")
    book = load_workbook(path if content is None else BytesIO(content), read_only=True, keep_links=False)
    try:
        sheet = book.active
        if "统一填报" in str(sheet["A1"].value) and sheet["D3"].value == "工号":
            return "个人汇总"
        match = re.match(r"附件([12])-表格([1-7])【([^】]+)】", path.name)
        if not match:
            raise ValueError("缺少部门和表号")
        group, number, label = match.groups()
        if group == "2" and "学工" in label and number == "5":
            number = "4"
        if group == "2" and "教务" in label:
            number = "6" if "一般性" in label else "5"
        code = group + "-" + number
        if code not in FORMS:
            raise ValueError("表号不在联系函内")
        unit, _, _, anchor = FORMS[code]
        if not any(u in label for u in unit.split("、")):
            raise ValueError("部门与编号不符")
        if "工作量" not in str(sheet[anchor].value) or sheet["A1"].value != "序号":
            raise ValueError("工作量表头与类别不符")
        return code
    finally:
        book.close()


@dataclass(frozen=True)
class Achievement:
    record_id: str
    form: str
    title: str
    occurred: date
    registered: datetime
    # 跨部门的同一作品/团队同类成果共用标识。等级序号越小级别越高。
    group_key: str = ""
    rank: int | None = None


def partition(records: list[Achievement], submitted: datetime | None = None):
    """按年度分组。实际报送时间优先，未报送时按截止时间提示。"""
    cutoff = submitted or DEADLINE
    if cutoff.utcoffset() is None:
        raise ValueError("报送时间须含时区")
    groups = {}
    seen = {}
    for row in records:
        if row.record_id in seen:
            if seen[row.record_id] != row:
                raise ValueError("同一成果编号有不一致的记录")
            continue
        seen[row.record_id] = row
        if row.occurred.year != YEAR:
            continue
        if not row.record_id.strip() or row.form not in FORMS or not row.title.strip():
            raise ValueError("成果标识、联系函表号或名称不完整")
        if row.registered.utcoffset() is None or row.rank is not None and row.rank < 1:
            raise ValueError("登记时间或等级不正确")
        key = ("group", row.group_key.strip()) if row.group_key.strip() else ("id", row.record_id)
        groups.setdefault(key, []).append(row)
    result = {"正常": [], "待补报": [], "待复核": [], "不重复计入": []}
    for rows in groups.values():
        if len(rows) > 1:
            if any(r.rank is None for r in rows):
                result["待复核"].extend(rows)
                continue
            rows.sort(key=lambda r: r.rank)
            if rows[0].rank == rows[1].rank:
                result["待复核"].extend(rows)
                continue
            result["不重复计入"].extend(rows[1:])
        winner = rows[0]
        late = winner.registered > cutoff or winner.occurred > cutoff.astimezone(DEADLINE.tzinfo).date()
        result["待补报" if late else "正常"].append(winner)
    return result


def departmental_xlsx(records, submitted=None, *, confirmed_end: date, correction=None):
    if confirmed_end != date(YEAR, 12, 31):
        raise ValueError("正式导出须确认全年截止日期为2026-12-31")
    groups = partition(records, submitted)
    if groups["待复核"]:
        raise ValueError("存在未核定的重复成果，暂不可正式导出")
    book = Workbook()
    for i, state in enumerate(("正常", "待补报")):
        sheet = book.create_sheet() if i else book.active
        sheet.title = state
        sheet.append(["联系函表号", "成果名称", "数量"])
        counts = Counter((r.form, r.title.strip()) for r in groups[state])
        for (code, title), count in sorted(counts.items()):
            sheet.append([code, title, count])
            sheet.cell(sheet.max_row, 2).data_type = "s"
        sheet.freeze_panes = "A2"
        sheet.column_dimensions["A"].width = 18
        sheet.column_dimensions["B"].width = 56
    if correction is not None:
        sheet = book.create_sheet("更正说明")
        for label, value in correction.items():
            sheet.append([label, value])
            sheet.cell(sheet.max_row, 2).data_type = "s"
        sheet.column_dimensions["A"].width = 20
        sheet.column_dimensions["B"].width = 65
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def preview(filename, content, unit, form):
    """只返回结构和行数。绝不计算、执行或回传模板公式。"""
    path = Path(filename)
    if form not in FORMS or unit not in FORMS[form][0].split("、"):
        raise ValueError("表号和责任单位不匹配")
    if path.suffix.lower() != ".xlsx":
        raise ValueError("请先在本机核对并另存为 xlsx，保留原件")
    check_container(content)
    if identify(path, content=content) != form:
        raise ValueError("请核对联系函编号")
    label = path.name.split("【", 1)[1].split("】", 1)[0].split("负责")[0].split("统计")[0]
    if unit not in label.split("、"):
        raise ValueError("责任部门不符")
    book = load_workbook(BytesIO(content), read_only=True, keep_links=False)
    try:
        sheet = book.active
        if len(book.sheetnames) != 1 or sheet.sheet_state != "visible":
            raise ValueError("需单张可见工作表")
        if not sheet.max_row or sheet.max_row > 5000 or not sheet.max_column or sheet.max_column > 80:
            raise ValueError("表格范围异常")
        cols = {"2-3": (4,), "2-4": (3, 4)}.get(form, (3,))
        expected = {"1-1":"获奖项目名称", "1-2":"竞赛名称", "1-3":"项目名称",
                    "1-4":"获奖项目名称", "1-5":"获奖项目名称", "1-6":"项目名称",
                    "2-1":"获奖项目名称", "2-2":"竞赛名称", "2-3":"项目数量",
                    "2-4":"指导学生组织名称", "2-5":"竞赛名称", "2-6":"获奖项目名称"}
        if "".join(str(sheet["C1"].value).split()) != expected[form]:
            raise ValueError("标题列表头不匹配")
        possible, check = [], []
        for row in sheet.iter_rows(min_row=FORMS[form][2]+1, max_col=max(cols)):
            titles = [row[i-1] for i in cols if row[i-1].value is not None]
            if not titles:
                continue
            clean = (len(titles) == 1 and titles[0].data_type == "s"
                     and str(titles[0].value).strip()
                     and not str(titles[0].value).lstrip().startswith(("=", "+", "-", "@")))
            (possible if clean else check).append(titles[0].row)
        return {"unit":unit, "form":form, "candidates":possible, "check":check,
                "notice":"仅检查模板和标题列。样例、合计、重复和身份均须另行核实，未写入成果。"}
    finally:
        book.close()


def check_container(content):
    from zipfile import ZipFile
    with ZipFile(BytesIO(content)) as archive:
        files = archive.infolist()
        if (len(files) > 256 or sum(f.file_size for f in files) > 32 * 1024**2
                or any(f.filename.lower().endswith(".bin") or "externallinks/" in f.filename.lower()
                       for f in files)):
            raise ValueError("请使用不含外链或宏的标准模板")
