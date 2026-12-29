"""申请目录与计分规则是多对多关系，目录只提供材料导航。"""
from pathlib import Path
import json

RULES = Path(__file__).resolve().parents[1] / "config" / "rules"


def application_catalog():
    items = json.loads((RULES / "application_catalog.json").read_text(encoding="utf8"))
    rules = json.loads((RULES / "sutuo_rules.json").read_text(encoding="utf8"))["items"]
    lookup = {r["id"]: r for r in rules}
    result = []
    for item in items:
        choices = []
        for key in item["rules"]:
            rule = lookup[key]
            if item["table"].replace("·", " ") not in rule["clause"]:
                raise ValueError("申请目录与计分表依据不一致")
            choices.append({"name": rule["name"], "proof": item.get("proof", rule["proof"])})
        result.append({**item, "choices": choices})
    return result
