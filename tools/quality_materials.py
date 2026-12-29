"""质检材料的本机 XLSX 拆分与合并，保留源行追溯。"""
from collections import defaultdict
from contextlib import ExitStack
from copy import copy
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import ZipFile, ZIP_DEFLATED
import re

from openpyxl import Workbook, load_workbook
from teacher.reporting import check_container


COLUMNS = {
    "序号": ("编号",), "活动名称": ("名称", "项目名称"), "活动级别": ("活动等级", "级别"),
    "主办单位": ("举办单位", "主办学院"), "开展时间": ("活动时间", "时间"), "地点": ("活动地点",),
    "负责人": ("联系人",), "长号&短号": ("长号＆短号", "联系电话", "联系方式"),
    "活动类型": ("活动性质",), "项目类别": ("活动类别", "项目类型"),
    "活动对象": ("对象", "活动对象范围"), "参与方式": ("参加方式", "参与形式", "参加形式"),
    "备注": ("说明",), "校区": ("活动校区",), "加分分值": ("分值", "参考学分", "加分"),
    "检查学院": ("检查二级学院", "二级学院"), "助理": ("检查助理", "质检助理"),
}


def normalized(value):
    return "".join(str(value if value is not None else "").split()).casefold()


def cell_value(cell):
    value = cell.value
    return getattr(value, "text", "[公式]") if cell.data_type == "f" and not isinstance(value, str) else value


ALIASES = {normalized(label): name for name, labels in COLUMNS.items() for label in (name, *labels)}


def plain(sheet, values):
    sheet.append(values)
    for cell in sheet[sheet.max_row]:
        if isinstance(cell.value, str):
            cell.data_type = "s"


def encode_book(book):
    with BytesIO() as output:
        book.save(output)
        return output.getvalue()


def read_file(name, data, stack):
    name = PurePosixPath(name.replace("\\", "/")).name
    if not name.lower().endswith(".xlsx"):
        raise ValueError("请使用 .xlsx 材料表")
    check_container(data)
    book = load_workbook(BytesIO(data), keep_links=False)
    stack.callback(book.close)
    if len(book.worksheets) != 1 or book.active.sheet_state != "visible":
        raise ValueError("每份材料须有一张可见工作表")
    sheet = book.active
    if sheet.max_row > 1000 or sheet.max_column > 60:
        raise ValueError("每份材料最多 1000 行、60 列")
    for number, cells in enumerate(sheet.iter_rows(max_row=min(sheet.max_row, 10)), 1):
        labels = [(ALIASES[normalized(cell.value)], cell.column) for cell in cells if normalized(cell.value) in ALIASES]
        header = dict(labels)
        if {"活动名称", "校区"} <= header.keys():
            if len(header) != len(labels):
                raise ValueError("材料中存在重复标准表头，请先核对")
            return name, sheet, number, header
    raise ValueError("前十行须包含活动名称和校区表头")


def copy_subset(source, rows):
    output = Workbook()
    sheet = output.active
    sheet.title = source.title
    remap = {old: new for new, old in enumerate(rows, 1)}
    for col, dim in source.column_dimensions.items():
        sheet.column_dimensions[col].width = dim.width
        sheet.column_dimensions[col].hidden = dim.hidden
    for old, new in remap.items():
        sheet.row_dimensions[new].height = source.row_dimensions[old].height
        for src in source[old]:
            value = cell_value(src)
            dst = sheet.cell(new, src.column, value)
            if isinstance(value, str):
                dst.data_type = "s"
            if src.has_style:
                dst.font, dst.fill, dst.border = copy(src.font), copy(src.fill), copy(src.border)
                dst.alignment, dst.protection = copy(src.alignment), copy(src.protection)
                dst.number_format = src.number_format
    for item in source.merged_cells.ranges:
        if all(row in remap for row in range(item.min_row, item.max_row + 1)):
            sheet.merge_cells(start_row=remap[item.min_row], end_row=remap[item.max_row],
                              start_column=item.min_col, end_column=item.max_col)
    return output


def split_file(info):
    name, sheet, number, header = info
    groups = defaultdict(list)
    issues = []
    for row in range(number+1, sheet.max_row+1):
        title = cell_value(sheet.cell(row, header["活动名称"]))
        campus = cell_value(sheet.cell(row, header["校区"]))
        if normalized(title):
            groups[str(campus).strip() if normalized(campus) else "校区待核"].append(row)
            if not normalized(campus):
                issues.append(["缺校区", name, row, str(title)])
        elif any(normalized(cell.value) for cell in sheet[row]):
            issues.append(["缺活动名称，未入拆分结果", name, row, ""])
    if len(groups) > 20:
        raise ValueError("校区分组超过 20，请核对校区列")
    checks = Workbook()
    plain(checks.active, ["事项", "来源工作簿", "原始行", "活动名称"])
    for issue in issues:
        plain(checks.active, issue)
    with BytesIO() as output:
        with ZipFile(output, "w", ZIP_DEFLATED) as archive:
            for index, (campus, rows) in enumerate(sorted(groups.items()), 1):
                safe = re.sub(r'[^\w\u4e00-\u9fff -]', "_", campus)[:40]
                archive.writestr(f"{index}-{safe}.xlsx", encode_book(copy_subset(sheet, list(range(1, number+1)) + rows)))
            archive.writestr("拆分核对.xlsx", encode_book(checks))
        return dict(groups=[dict(campus=campus, count=len(rows)) for campus, rows in sorted(groups.items())],
                    rows=sum(map(len, groups.values())), issues=issues, merged=0), output.getvalue()


def merge_files(infos):
    records = []
    fingerprints = defaultdict(list)
    seen_titles = set()
    issues = []
    merged = 0
    for name, sheet, number, header in infos:
        for row in range(number+1, sheet.max_row+1):
            values = {key: cell_value(sheet.cell(row, col)) for key, col in header.items() if key != "序号"}
            if not any(normalized(value) for value in values.values()):
                continue
            identity = tuple(normalized(values.get(key)) for key in ("活动名称", "开展时间", "地点", "校区"))
            title = identity[0]
            if not title:
                issues.append(["缺活动名称，未入合并结果", name, row, ""])
                continue
            candidates = fingerprints[identity] if all(identity) else []
            match = next((entry for entry in candidates if not any(
                normalized(value) and normalized(entry[0].get(key)) and normalized(value) != normalized(entry[0][key])
                for key, value in values.items())), None)
            if match is not None:
                match[0].update({key: value for key, value in values.items() if not normalized(match[0].get(key))})
                match[1].append((name, row))
                merged += 1
                issues.append(["精确重复已合并", name, row, values["活动名称"]])
                continue
            if title in seen_titles:
                issues.append(["同名记录待核，均已保留", name, row, values["活动名称"]])
            if not all(identity):
                issues.append(["缺时间、地点或校区，未自动去重", name, row, values["活动名称"]])
            seen_titles.add(title)
            record = (values, [(name, row)])
            records.append(record)
            candidates.append(record)
    output = Workbook()
    sheet = output.active
    sheet.title = "合并结果"
    source = output.create_sheet("来源")
    check = output.create_sheet("合并核对")
    plain(sheet, list(COLUMNS))
    plain(source, ["合并序号", "来源工作簿", "原始行"])
    plain(check, ["事项", "来源工作簿", "原始行", "活动名称"])
    for index, (values, sources) in enumerate(records, 1):
        plain(sheet, [index] + [values.get(key) for key in COLUMNS if key != "序号"])
        for name, row in sources:
            plain(source, [index, name, row])
    for issue in issues:
        plain(check, issue)
    return dict(rows=len(records), merged=merged, issues=issues, groups=[]), encode_book(output)


def process_materials(operation, files):
    with ExitStack() as stack:
        infos = [read_file(name, data, stack) for name, data in files]
        if len({name for name, *_ in infos}) != len(infos):
            raise ValueError("请为同名文件使用不同的名称以保留来源")
        return split_file(infos[0]) if operation == "split" else merge_files(infos)
