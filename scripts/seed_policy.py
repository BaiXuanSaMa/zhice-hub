# -*- coding: utf-8 -*-
"""离线演示政策库 seed（task-27 / E2 验收可调用）。

首启 SQLite 时 policy_documents 为空，前端「政策库」页会空白。本脚本从
data/policy/compiled/ 的编译产物**幂等**建档/建版本/发布（至少 workload）：

    python scripts/seed_policy.py                 # seed 全部产物并发布，可重复执行
    python scripts/seed_policy.py --check         # 只校验（未 seed 时返回非 0，E2 用）
    python scripts/seed_policy.py --pack workload # 只 seed 指定 pack
    python scripts/seed_policy.py --no-publish    # 只建档/建版本
    python scripts/seed_policy.py --db-url sqlite:///...   # 指定数据库（默认 DATABASE_URL/DB_PATH）

行为与边界：
- 只用 PolicyStore 的公开方法，不改 policy 表以外的任何业务数据；
- **不修改 config/rules/*.json**，也不重新解析源文档（只吃编译产物）；
- 已有 current_version 的文档跳过发布；重复执行不会产生重复文档/版本；
- 缺文号/生效日的文档被发布门禁拦下，只保留 draft（契约 §3.2），
  离线演示至少保证 workload（示例〔2024〕11 号）是已发布状态。

退出码：0 = 成功/校验通过；1 = seed 失败或 --check 未通过；2 = 编译产物缺失且无法自动生成。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _ensure_compiled(quiet: bool = False) -> bool:
    from policy.packs import compiled_dir

    if (compiled_dir() / "index.json").is_file():
        return True
    if not quiet:
        print("编译产物缺失，先执行一次编译 ...")
    from policy.artifacts import write_all

    result = write_all()
    for error in result.get("errors") or []:
        print("  [编译失败] " + str(error.get("source")) + "：" + str(error.get("error")))
    if result.get("missing"):
        for item in result["missing"]:
            print("  [缺少来源] " + str(item.get("source")))
    ok = not result.get("errors") and (compiled_dir() / "index.json").is_file()
    if ok and not quiet:
        print("编译完成：" + str(len(result.get("artifacts") or [])) + " 篇")
    return ok


def _ensure_database(db_url: str | None = None) -> None:
    from db.session import configure_engine, database_url, init_db

    if db_url:
        configure_engine(db_url)
    resolved = database_url()
    if resolved.startswith("sqlite"):
        # 离线验收常见路径：库还没建过表时自动 create_all（幂等）；生产 PG 由 Alembic 负责
        init_db()


def _print_blockers(result: dict) -> None:
    for item in result.get("publish_blocked") or []:
        problems = "；".join(str(problem) for problem in (item.get("problems") or [])[:2])
        print("  - 未发布 " + str(item.get("pack")) + "/" + str(item.get("doc_key"))
              + "：发布门禁未通过（" + problems + "）")


def _run_check(store, quiet: bool) -> int:
    from policy.seed import check_seed

    report = check_seed(store)
    if quiet:
        return 0 if report["ok"] else 1
    print("检查 policy seed：文档 " + str(report["documents"])
          + "（已发布 " + str(len(report["published_documents"])) + "，draft " + str(report["drafts"]) + "）")
    for item in report["published_documents"]:
        print("  ✓ " + str(item.get("pack")) + " / " + str(item.get("title"))
              + "：" + str(item.get("version_label"))
              + "（条款 " + str(item.get("clause_count")) + "）")
    if report["problems"]:
        print("[FAIL] " + "；".join(report["problems"]))
        return 1
    print("[OK] policy seed 已就绪：政策库有已发布文档，可重复执行")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="离线演示政策库 seed（幂等建档/发布）")
    parser.add_argument("--check", action="store_true", help="只校验 seed 结果，不写入")
    parser.add_argument("--pack", default="", help="只 seed 指定 pack，逗号分隔，如 workload,sutuo")
    parser.add_argument("--no-publish", action="store_true", help="只建档/建版本，不发布")
    parser.add_argument("--db-url", default="", help="覆盖数据库连接串（默认 DATABASE_URL / DB_PATH）")
    parser.add_argument("--quiet", action="store_true", help="精简输出")
    args = parser.parse_args(argv)

    if not _ensure_compiled(quiet=args.quiet):
        print("[FAIL] 编译产物不可用，请先运行 python scripts/compile_policy.py")
        return 2
    try:
        _ensure_database(args.db_url or None)
    except Exception as exc:  # noqa: BLE001 - 数据库不可用时给出人话错误
        print("[FAIL] 数据库不可用：" + type(exc).__name__ + ": " + str(exc))
        return 1

    from policy.store import PolicyStore

    store = PolicyStore()
    if args.check:
        try:
            return _run_check(store, args.quiet)
        except Exception as exc:  # noqa: BLE001
            print("[FAIL] policy 表不可用（是否已 run migrations？）：" + str(exc))
            return 1

    packs = [item.strip() for item in args.pack.split(",") if item.strip()] or None
    from policy.seed import seed_policy

    try:
        result = seed_policy(store, packs=packs, publish=not args.no_publish)
    except Exception as exc:  # noqa: BLE001
        print("[FAIL] seed 执行失败：" + type(exc).__name__ + ": " + str(exc))
        return 1

    if not args.quiet:
        print("Policy seed：编译产物 " + str(result["documents_total"]) + " 篇"
              + "（目录 " + result["compiled_root"] + "）")
        print("  文档：新建 " + str(result["documents_created"]) + "，复用 " + str(result["documents_reused"]))
        print("  版本：新建 " + str(result["versions_created"]) + "，复用 " + str(result["versions_reused"]))
        print("  发布：" + str(result["published"]) + " 篇；已有 current_version 跳过 "
              + str(result["publish_skipped_existing_current"]) + " 篇")
        _print_blockers(result)
    for error in result["errors"]:
        print("[FAIL] " + str(error))
    if not result["ok"]:
        return 1
    if not args.quiet:
        print("[OK] policy seed 完成（幂等，可重复执行）；--check 可校验")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
