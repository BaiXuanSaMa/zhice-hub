"""仅接受专门的个人登记模板。部门统计表不具备个人确认字段。"""
from datetime import date, datetime
from io import BytesIO

from fastapi import APIRouter, UploadFile, Response
from openpyxl import Workbook, load_workbook
from sqlalchemy import select

from api.deps import AdminUser
from api.errors import ApiError
from api.routers.claims import Claim, P, register
from db.session import session_scope
from teacher.reporting import check_container

router = APIRouter(prefix="/api/trial/import-claims", tags=["trial"])
HEADERS = ("成果名称", "作品编号", "获奖或结题日期", "成果类型", "子类", "级别", "奖项或名次", "指导教师编号与百分比")
TYPES = {
    "高级别学科竞赛": ("high_excellent", "high_discipline"),
    "一般性学科竞赛": ("general", "general_discipline"),
    "顶级赛事突破": ("high_breakthrough", "top_competition"),
    "顶级赛事优秀": ("high_excellent", "top_competition"),
    "挑战杯专项": ("high_excellent", "challenge_cup_special"),
    "体育艺术": ("high_excellent", "arts_sports"),
    "大创及攀登结题": ("high_excellent", "dachuang"),
    "校级大创结题": ("general", "school_dachuang"),
    "社会实践重点团队": ("high_excellent", "social_practice"),
}


def template():
    book = Workbook()
    sheet = book.active
    sheet.title = "个人登记"
    sheet.append(HEADERS)
    sheet.freeze_panes = "A2"
    for cell in sheet[1]:
        sheet.column_dimensions[cell.column_letter].width = 32
    guide = book.create_sheet("填写说明")
    guide.column_dimensions["A"].width = 110
    for line in ["仅填写第一张表。每行一个成果，最多100行，不能包含公式、真实姓名或学生资料。",
                 "编号用字母、数字、短横线或下划线。同一作品始终沿用同一编号。日期格式为 2026-01-15。",
                 "按指导顺序填写试用编号和整数比例，虚构示例为 A01=60,B02=40。单人填写 A01=100。",
                 "不要把部门报送表粘贴到本表。导入后全体指导教师分别确认，再由学院审核。",
                 "顶级赛事子类填写中国国际大学生创新大赛、小挑或大挑。大创及攀登须已结题，奖项留空。",
                 "社会实践重点团队用年度统一团队编号，限1至2位教师。确认后在子类填“已立项且非教学计划内实践”。",
                 "级别填写校级重点团队、省级重点团队或国家级重点团队，奖项留空。日期填立项日。",
                 "成果类型须从下列名称中选择。子类、级别和奖项按制度填写，如省级、第一顺位奖。", *TYPES]:
        guide.append([line])
    output = BytesIO()
    book.save(output)
    return output.getvalue()


@router.get("")
def download(user: AdminUser):
    return Response(template(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename=claims.xlsx"})


def parse(content):
    check_container(content)
    book = load_workbook(BytesIO(content), read_only=True, keep_links=False)
    try:
        sheet = book["个人登记"]
        if (book.sheetnames != ["个人登记", "填写说明"] or sheet.sheet_state != "visible"
                or sheet.max_column != 8 or not 2 <= sheet.max_row <= 101 or next(sheet.values) != HEADERS):
            raise ValueError("模板不符")
        items = []
        for n, row in enumerate(sheet.iter_rows(min_row=2),2):
            if all(c.value is None for c in row):
                continue
            try:
                if any(c.data_type in ("f","e") for c in row):
                    raise ValueError("禁止公式")
                values = [str(c.value or "").strip() for c in row]
                title,key,day,kind,sub,level,award,team = values
                if isinstance(row[2].value, datetime):
                    day = row[2].value.date().isoformat()
                if not title or title[0] in "=+-@":
                    raise ValueError("标题异常")
                category, comp = TYPES[kind]
                advisors = []
                for pair in team.replace("，", ",").split(","):
                    ident, share = pair.split("=")
                    advisors.append(dict(teacher_id=ident.strip(), percent=int(share)))
                items.append((n, Claim(title=title, work_key=key, occurred=date.fromisoformat(day),
                    category=category, competition_type=comp, subcategory=sub,
                    level=level, award=award, advisors=advisors)))
            except (ValueError, KeyError, TypeError):
                raise ApiError(422, "ROW", f"第{n}行格式异常，请核对日期、类型、比例和公式") from None
        if not items:
            raise ValueError("空表")
        return items
    finally:
        book.close()


@router.post("")
def batch(file: UploadFile, user: AdminUser, confirm: bool = False):
    data = file.file.read(2 * 1024**2 + 1)
    if len(data) > 2 * 1024**2:
        raise ApiError(413, "SIZE", "个人登记表上限为2 MB")
    try:
        items = parse(data)
    except ApiError:
        raise
    except Exception:
        raise ApiError(422, "TEMPLATE", "请使用个人登记模板，填写1至100条，不含宏、外链或公式") from None
    with session_scope() as db:
        seen = set()
        for n, item in items:
            key = (item.occurred.year,item.competition_type,item.work_key.upper())
            if key in seen or db.scalar(select(P.id).where(P.year==key[0], P.competition_type==key[1],
                    P.work_key==key[2], P.source.in_(["pending","approved"]))):
                raise ApiError(409, "DUPLICATE", f"第{n}行与同年同类作品重复，请人工核对")
            seen.add(key)
            try:
                register(db,item,user,imported=True)
            except ApiError as exc:
                raise ApiError(422, "ROW", f"第{n}行未通过校验，请核实教师编号、比例和成果规则") from exc
        if not confirm:
            db.rollback()
    return {"count":len(items), "saved":confirm}
