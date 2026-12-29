# -*- coding: utf-8 -*-
"""创建/更新登录账号（学生、教师、管理员），供运维与答辩前准备使用。

为什么需要这个脚本：
    生产环境默认不灌 demo 账号（ALLOW_DEMO_LOGIN=0 / SEED_DEMO_DATA=0），
    而"怎么给人开账号"此前只能靠启动种子或手改数据库——两条路都不适合运维：
    手改库容易漏 password_hash 的算法口径，启动种子又会把演示账号一起带出来。

用法：
    python scripts/create_user.py --username 9900000001 --role student \
        --student-id 9900000001 --name 示例学生01 --password Strong-Pass-2026
    python scripts/create_user.py --username T9900001 --role teacher \
        --teacher-id T9900001 --name 示例教师02 --college 示例学院 --scope 学院 \
        --password Strong-Pass-2026
    python scripts/create_user.py --username root_admin --role admin \
        --name 系统管理员 --scope 全校 --password Strong-Pass-2026
    # 管理员不要求 --teacher-id（登录后 scope 恒为全校）；
    # 仅当这个管理员本身就是教师、且以后要按本院统计时，才额外传 --teacher-id T2026xxx

语义：
    * **幂等**：账号已存在则更新（角色/姓名/绑定/口令/状态），不会重复插入；
    * 教师账号会同步 upsert teachers 表（scope/college 落到教师档案，数据范围才生效）；
    * 每次执行写一条 audit_log（action=admin.user.create），带 actor 与变更摘要；
    * 管理员**必须**显式 --scope 全校：否则账号建出来仍是"学院"范围但角色是 admin，
      两者矛盾，后续范围判定会按 admin 放行到全校，等于悄悄开了全校权限；
    * --password 留空时不改口令（用于只改姓名/范围），但新建账号必须给口令。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ROLES = ("student", "teacher", "admin")
UNIVERSITY_WIDE = "全校"
MIN_PASSWORD_LENGTH = 8


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="创建或更新登录账号（幂等）")
    parser.add_argument("--username", required=True, help="登录名（学生填学号、教师填工号）")
    parser.add_argument("--role", required=True, choices=ROLES, help="角色")
    parser.add_argument("--student-id", default="", help="学生学号（role=student 时必填）")
    parser.add_argument("--teacher-id", default="", help="教师工号（role=teacher/admin 时必填）")
    parser.add_argument("--name", default="", help="显示姓名（真实姓名或岗位名）")
    parser.add_argument("--college", default="", help="所属学院（教师数据范围依据）")
    parser.add_argument("--scope", default="", help="数据范围：学院 / 全校")
    parser.add_argument("--password", default="", help="明文口令（留空表示不改口令）")
    parser.add_argument("--actor", default="cli", help="审计里的操作者标识")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    return parser


def _validate(args: argparse.Namespace) -> None:
    """参数自检：不合格就拒绝执行，不做"尽力而为"的猜测。"""
    if args.role == "student" and not args.student_id:
        raise SystemExit("role=student 时必须提供 --student-id")
    if args.role == "teacher" and not args.teacher_id:
        raise SystemExit("role=teacher 时必须提供 --teacher-id（教师数据范围挂靠在工号上）")
    # 管理员不强制工号：api/accounts.build_auth_user 对 admin 直接把 scope 定为「全校」，
    # 不依赖 teachers 表。运维常见的诉求就是"先开一个能登录的管理员"，不该逼他编一个工号。
    # 若确实需要把管理层教师绑到具体工号（例如以后要按本院统计），再显式传 --teacher-id。
    if args.role == "admin" and args.scope != UNIVERSITY_WIDE:
        raise SystemExit(
            "role=admin 必须显式 --scope 全校：否则角色是管理员而数据范围仍是学院，"
            "范围判定会按 admin 直接放行到全校，账号权限与实际意图不符"
        )
    if args.password and len(args.password) < MIN_PASSWORD_LENGTH:
        raise SystemExit("--password 至少 " + str(MIN_PASSWORD_LENGTH) + " 位")


def _scope_of(args: argparse.Namespace, existing: str | None) -> str:
    """范围取值：显式 --scope > 角色默认（admin 全校 / 其余学院）> 库中原值。"""
    if args.scope:
        return args.scope
    if args.role == "admin":
        return UNIVERSITY_WIDE
    if existing:
        return existing
    return "学院"


def create_user(args: argparse.Namespace) -> dict:
    """执行创建/更新，返回变更摘要（供 --json 输出与审计使用）。"""
    from sqlalchemy import select

    from api import security
    from data_access import repository as repo
    from db import models as m
    from db.session import session_scope

    _validate(args)
    username = args.username.strip()
    display_name = args.name.strip() or username
    student_id = args.student_id.strip() or None
    teacher_id = args.teacher_id.strip() or None
    college = args.college.strip() or None
    changes: dict = {}

    with session_scope() as session:
        # 与仓库其他数据访问代码保持一致的 SQLAlchemy 2.0 风格（select(Model)）
        existing = session.execute(
            select(m.User).where(m.User.username == username)
        ).scalars().first()
        existing_scope = ""
        if existing is not None and existing.teacher_id:
            teacher_row = session.get(m.Teacher, existing.teacher_id)
            existing_scope = (teacher_row.scope if teacher_row is not None else "") or ""
        scope = _scope_of(args, existing_scope)

        if existing is None:
            if not args.password:
                raise SystemExit("新建账号必须提供 --password")
            user = m.User(id="u-" + username, username=username, role=args.role)
            session.add(user)
            changes["created"] = True
        else:
            user = session.get(m.User, existing.id)
            changes["created"] = False

        user.role = args.role
        user.display_name = display_name
        user.college = college
        user.student_id = student_id
        user.teacher_id = teacher_id
        user.status = "active"
        if args.password:
            # 统一走 api.security.hash_password：与登录校验同一套算法（argon2 / pbkdf2 回退）
            user.password_hash = security.hash_password(args.password)
            changes["password_reset"] = True

        if teacher_id:
            # 教师档案是数据范围的挂靠对象：scope/college 必须与账号一致，否则范围判定拿不到
            teacher = session.get(m.Teacher, teacher_id)
            if teacher is None:
                teacher = m.Teacher(teacher_id=teacher_id, name=display_name)
                session.add(teacher)
                changes["teacher_created"] = True
            teacher.name = display_name
            teacher.college = college
            teacher.role = args.role
            teacher.scope = scope
            teacher.user_id = user.id
            teacher.status = "active"

        changes.update({
            "user_id": user.id,
            "username": username,
            "role": args.role,
            "scope": scope,
            "college": college,
            "student_id": student_id,
            "teacher_id": teacher_id,
            "display_name": display_name,
        })

    # 审计：谁在什么时候给谁开了什么权限（管理员账号的创建尤其必须留痕）
    repo.write_audit(
        actor_id=args.actor,
        action="admin.user.create",
        target=username,
        detail=changes,
    )
    return changes


def main(argv: list[str] | None = None) -> int:
    import json as _json

    args = build_parser().parse_args(argv)
    result = create_user(args)
    if args.json:
        print(_json.dumps(result, ensure_ascii=False, indent=2))
    else:
        action = "已创建" if result.get("created") else "已更新"
        head = "[OK] " + action + "账号 " + str(result["username"])
        tail = "（role=" + str(result["role"]) + "，scope=" + str(result["scope"]) + "）"
        print(head + tail)
        if result.get("password_reset"):
            print("     口令已重置")
        if result.get("teacher_created"):
            print("     已同步创建教师档案")
        print("     已写入审计：action=admin.user.create")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
