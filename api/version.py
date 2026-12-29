# -*- coding: utf-8 -*-
"""版本号唯一来源。

为什么单独成文件（而不是放 api/main.py）：
    api/main.py 在模块级执行 create_app()（会跑启动安全校验），
    任何模块 from api.main import ... 都会顺带触发应用构建 + 校验，
    在测试与脚本里极易踩到「只是想读个版本号却报 JWT_SECRET 未配置」。

升级版本时同步这几处：
    1. 本文件 VERSION
    2. web/package.json 的 version
    3. README.md 标题里的版本
    4. CHANGELOG.md 顶部新增一节
"""
from __future__ import annotations

VERSION = "2.1.0"

__all__ = ["VERSION"]
