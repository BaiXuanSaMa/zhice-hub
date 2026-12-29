# -*- coding: utf-8 -*-
"""编译 data/docs 下的制度文件为 policy 编译产物（data/policy/compiled）。

用法：
    python scripts/compile_policy.py            # 编译全部 pack 并写盘
    python scripts/compile_policy.py --pack sutuo
    python scripts/compile_policy.py --check    # 只校验产物是否最新，不写盘（CI/验收用）

退出码：0 成功；1 有编译失败 / 必填来源缺失 / --check 时产物过期。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from policy.artifacts import build_all, compare_existing, write_all  # noqa: E402


def _print_doc_table(items: list[dict]) -> None:
    for item in items:
        spec = item["spec"]
        compiled = item["compiled"]
        blockers = len(item["report"].publish_blockers)
        print(
            "  - " + spec["pack"] + "/" + spec["doc_key"]
            + "：条款 " + str(len(compiled.clauses))
            + "，表格 " + str(len(compiled.tables))
            + (("，发布门禁 " + str(blockers) + " 项") if blockers else "")
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="编译政策文档为 policy 产物")
    parser.add_argument("--pack", default=None, help="只编译指定政策包")
    parser.add_argument("--check", action="store_true", help="只校验产物是否最新，不写盘")
    parser.add_argument("--quiet", action="store_true", help="精简输出")
    args = parser.parse_args(argv)

    if args.check:
        result = build_all(pack=args.pack)
        compare = compare_existing(result)
        print("检查 policy 编译产物：" + str(len(result["artifacts"])) + " 篇")
        if not args.quiet:
            _print_doc_table(result["artifacts"])
            for warning in result["warnings"]:
                print("  ! " + warning)
        if compare["problems"]:
            print("\n[FAIL] 编译产物校验未通过：")
            for problem in compare["problems"]:
                print("  - " + problem)
            return 1
        print("[OK] 编译产物齐全且与数据源一致")
        return 0

    result = write_all(pack=args.pack)
    print("编译 policy 产物：成功 " + str(len(result["artifacts"])) + " 篇")
    if not args.quiet:
        _print_doc_table(result["artifacts"])
        for warning in result["warnings"]:
            print("  ! " + warning)
        print("  产物目录：" + str(Path(result["index_file"]).parent))
    if result["missing"]:
        print("\n[FAIL] 必填来源缺失：")
        for item in result["missing"]:
            print("  - " + str(item.get("source")))
        return 1
    if result["errors"]:
        print("\n[FAIL] 编译失败：")
        for error in result["errors"]:
            print("  - " + str(error.get("source")) + "：" + str(error.get("error")))
        return 1
    print("[OK] 编译完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
