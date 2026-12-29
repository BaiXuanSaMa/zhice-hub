from types import SimpleNamespace
from datetime import date
from io import BytesIO
from zipfile import ZipFile
from openpyxl import Workbook, load_workbook
import pytest
from api.errors import ApiError
from api.routers import quality as q, trial
from db.session import session_scope
from db import models as m
from tools.quality_materials import process_materials


def test_isolate_and_publish(db_engine):
    def create(name, org, role, college):
        from fastapi import Response
        trial.issue(trial.Invite(username=name, college=college, duty=role, org=org,
                                 campuses=["甲区"] if org else []),
                    SimpleNamespace(user_id="admin"), Response())
        with session_scope() as db:
            account = db.query(m.User).filter_by(username=name).one()
            account.status = "active"
            return SimpleNamespace(user_id=account.id, student_id=account.student_id)
    lead = create("lead","QA","leader","一院")
    one = create("one","QA","member","一院")
    two = create("two","QA","member","二院")
    other = create("other","QB","member","一院")
    guest = create("guest",None,"student","一院")
    assert q.history(guest) == {"allowed":False}
    body = q.Schedule(monday="2026-12-21",tasks=[
        dict(title="核表",campus="甲区"), dict(title="校对",campus="甲区")])
    for account in [one,two,guest,other]:
        with pytest.raises(ApiError):
            q.schedule(body,account)
    draft = q.schedule(body,lead)
    assert not q.history(one)["items"] and not q.history(lead)["items"]
    chosen = [t["account"] for t in draft["items"]]
    assert set(chosen) == {"one","two"}
    body.confirm = chosen[::-1]
    with pytest.raises(ApiError):
        q.schedule(body,lead)
    body.confirm = chosen
    assert q.schedule(body,lead)["published"]
    with pytest.raises(ApiError):
        q.schedule(body,lead)
    assert not q.history(other)["items"]
    assert len(q.history(lead)["items"]) == 2
    assert [t["account"] for t in q.history(one)["items"]] == ["one"]
    body.monday = date(2026,12,28)
    body.confirm = None
    assert [t["account"] for t in q.schedule(body,lead)["items"]] == chosen[::-1]

    duty = q.DutySchedule(starts="2026-12-01", ends="2027-01-30", version=0,
                          slots=[dict(weekday=1, period="一二节", campus="甲区", account="one"),
                                 dict(weekday=1, period="一二节", campus="甲区", account="two")])
    with pytest.raises(ApiError):
        q.save_duty(duty, one)
    assert q.save_duty(duty, lead)["version"] == 1
    with pytest.raises(ApiError):
        q.save_duty(duty, lead)
    assert [slot["account"] for slot in q.fixed_duty(one)["slots"]] == ["one"]
    assert q.fixed_duty(other)["slots"] == []
    assert len(q.fixed_duty(lead)["slots"]) == 2
    constrained = q.Schedule(monday="2026-12-28", compare_monday="2026-12-21", tasks=[
        dict(title="核表", campus="甲区", campus_only=True, avoid_college="一院"),
        dict(title="普通任务", campus="乙区"),
    ])
    preview = q.schedule(constrained, lead)
    assert preview["items"][0]["account"] == "two"
    assert preview["items"][1]["support"]
    assert any(row["title"] == "普通任务" and row["before"] is None for row in preview["differences"])
    constrained.tasks[0].campus = "乙区"
    with pytest.raises(ApiError, match="符合校区"):
        q.schedule(constrained, lead)
    constrained.tasks[0].campus = "甲区"
    constrained.confirm = [row["account"] for row in preview["items"]]
    with pytest.raises(ApiError, match="重新预览"):
        q.schedule(constrained, lead)
    constrained.preview_token = preview["preview_token"]
    assert q.schedule(constrained, lead)["published"]


def test_material_split_and_merge_synthetic():
    def fixture(rows):
        book = Workbook()
        sheet = book.active
        sheet.merge_cells("A1:E1")
        sheet["A1"] = "合成质检材料"
        sheet.append(["活动名称", "活动时间", "活动地点", "校区", "备注"])
        for row in rows:
            sheet.append(row)
        sheet.column_dimensions["A"].width = 24
        sheet.row_dimensions[3].height = 25
        out = BytesIO()
        book.save(out)
        return out.getvalue()

    first = fixture([("虚构活动", "周一", "一室", "甲区", "=SUM(1,2)"),
                     ("合成材料", "周一", "二室", "乙区", ""),
                     ("待核校区", "周一", "二室", None, "")])
    second = fixture([("虚构活动", "周一", "一室", "甲区", "=SUM(1,2)"),
                      ("虚构活动", "周二", "一室", "甲区", "")])
    result, archive = process_materials("split", [("合成甲.xlsx", first)])
    assert result["rows"] == 3 and result["issues"][0][0] == "缺校区"
    with ZipFile(BytesIO(archive)) as zipped:
        file = next(name for name in zipped.namelist() if name.endswith("甲区.xlsx"))
        book = load_workbook(BytesIO(zipped.read(file)))
        assert "拆分核对.xlsx" in zipped.namelist()
        assert "A1:E1" in book.active.merged_cells
        assert book.active.column_dimensions["A"].width == 24
        assert book.active.row_dimensions[3].height == 25
        assert book.active["E3"].value == "=SUM(1,2)" and book.active["E3"].data_type == "s"
        book.close()
    result, content = process_materials("merge", [("合成甲.xlsx", first), ("合成乙.xlsx", second)])
    assert result["rows"] == 4 and result["merged"] == 1
    assert any(row[0] == "同名记录待核，均已保留" for row in result["issues"])
    book = load_workbook(BytesIO(content))
    assert book.sheetnames == ["合并结果", "来源", "合并核对"]
    assert (1, "合成乙.xlsx", 3) in list(book["来源"].values)
    book.close()
