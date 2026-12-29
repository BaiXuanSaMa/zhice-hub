"""公开版应用名称。"""
from __future__ import annotations

import os


def display_name() -> str:
    return os.getenv("APP_NAME") or "智策中枢"
