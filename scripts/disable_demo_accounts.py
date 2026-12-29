# -*- coding: utf-8 -*-
"""生产安全检查：禁用并清空 demo 账号口令。

用法：
    python scripts/disable_demo_accounts.py
    python scripts/disable_demo_accounts.py --json

适用：已有离线演示库要转生产，或部署后发现 demo 账号仍可登录。
幂等；只改 users 表的 demo 用户名（教师 T9900001/T9900002/T9900003 + 演示学号），
不改学生/教师业务数据，不碰 policy/rules。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true", help="以 JSON 输出")
    args = parser.parse_args()

    from api.seed import disable_demo_accounts

    result = disable_demo_accounts()
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"[OK] 已禁用 demo 账号 {result.get('disabled', 0)} 个，并清空其口令")
        if result.get("usernames"):
            print("     " + ", ".join(result["usernames"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
