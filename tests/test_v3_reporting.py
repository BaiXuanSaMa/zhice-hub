from dataclasses import replace
from datetime import date, timedelta
from io import BytesIO

from openpyxl import load_workbook
import pytest

from teacher.reporting import Achievement, DEADLINE, departmental_xlsx, partition

end = date(2026, 12, 31)
sample = Achievement("one", "2-4", "虚构活动", date(2026, 12, 2), DEADLINE - timedelta(days=1))


def test_period_and_submission():
    late = replace(sample, record_id="two", registered=DEADLINE + timedelta(minutes=1))
    old = replace(sample, record_id="old", occurred=date(2025, 12, 31))
    groups = partition([old, sample, sample, late])
    assert groups["正常"] == [sample]
    assert groups["待补报"] == [late]
    assert partition([sample], DEADLINE - timedelta(days=2))["待补报"] == [sample]
    with pytest.raises(ValueError):
        departmental_xlsx([sample], confirmed_end=date(2026, 12, 1))


def test_team_never_accumulates():
    low = replace(sample, group_key="team", rank=3)
    high = replace(low, record_id="two", rank=1)
    result = partition([low, high])
    assert result["正常"] == [high]
    assert result["不重复计入"] == [low]
    with pytest.raises(ValueError):
        departmental_xlsx([low, replace(high, rank=3)], confirmed_end=end)
    with pytest.raises(ValueError):
        partition([sample, replace(sample, title="不同记录")])


def test_only_names_counts_and_form_in_report():
    row = replace(sample, title="=1+1")
    data = departmental_xlsx([row, replace(row, record_id="two")], confirmed_end=end)
    book = load_workbook(BytesIO(data))
    assert book.sheetnames == ["正常", "待补报"]
    assert list(book.active.values) == [("联系函表号","成果名称","数量"),("2-4","=1+1",2)]
    assert book.active["B2"].data_type == "s"
