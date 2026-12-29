# -*- coding: utf-8 -*-
"""全局配置：环境变量、路径、运行模式开关。

设计原则：
1. 所有密钥只从环境变量 / .env 读取，绝不写死在代码里；
2. 没有大模型 Key 时自动进入离线模式，规则与检索仍可工作（演示兜底）；
3. 所有路径基于项目根目录，换机器不用改代码。
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# ---------- 路径 ----------
DATA_DIR = BASE_DIR / "data"
DOCS_DIR = DATA_DIR / "docs"
SEEDS_DIR = DATA_DIR / "seeds"
RULES_DIR = BASE_DIR / "config" / "rules"
DB_PATH = Path(os.getenv("DB_PATH") or (DATA_DIR / "campus.db"))

# ---------- 大模型（OpenAI 兼容） ----------
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1")
LLM_API_KEY = os.getenv("LLM_API_KEY", "").strip()
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-chat")
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.2"))
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "45"))
LLM_MAX_RETRIES = 0  # 每次预留只覆盖一次请求
try:
    LLM_RESERVE_FEN = int(os.getenv("LLM_RESERVE_FEN", "0"))
except ValueError:
    LLM_RESERVE_FEN = 0
LLM_AUTHORIZED = os.getenv("LLM_AUTHORIZED", "").strip() == "yes"
# 反思校验要不要再调用一次模型：on = 调（更稳、更贵），off = 只跑规则校验
LLM_REFLECT = os.getenv("LLM_REFLECT", "off").strip().lower() not in ("off", "0", "false")

# ---------- Embedding（可选，用于混合检索） ----------
# 默认对接智谱 embedding-3（OpenAI 兼容 /embeddings 端点）；
# 也支持任何同协议的向量服务，改这三项即可。
EMBED_BASE_URL = os.getenv("EMBED_BASE_URL", "https://open.bigmodel.cn/api/paas/v4").strip()
EMBED_API_KEY = os.getenv("EMBED_API_KEY", "").strip()
EMBED_MODEL = os.getenv("EMBED_MODEL", "embedding-3")
EMBED_TIMEOUT = float(os.getenv("EMBED_TIMEOUT", "30"))
# 混合检索里向量得分的权重：0 = 纯 BM25，1 = 纯向量。0.4 是中文制度文本的折中值。
EMBED_WEIGHT = float(os.getenv("EMBED_WEIGHT", "0.4"))
# 向量维度（CR-03）：pgvector 列 policy_clauses.embedding 与接口 dimensions 必须一致；
# 改维度后需重建向量索引（SQLite 测试不启用向量，只校验口径）。
EMBED_DIM = int(os.getenv("EMBED_DIM", "1024"))
# 是否在 /embeddings 请求体显式带 dimensions：部分 OpenAI 兼容服务不认，
# 关掉（EMBED_SEND_DIMENSIONS=0）仍按返回向量维度校验并自动降级 BM25。
EMBED_SEND_DIMENSIONS = os.getenv("EMBED_SEND_DIMENSIONS", "1").strip().lower() not in (
    "off", "0", "false", "no",
)

# ---------- 教务 / 模拟教务 ----------
MOCK_EDU_BASE = os.getenv("MOCK_EDU_BASE", "http://127.0.0.1:8765").rstrip("/")
REAL_EDU_BASE = os.getenv("REAL_EDU_BASE", "").rstrip("/")

# ---------- 运行模式 ----------
_OFFLINE_SWITCH = os.getenv("OFFLINE_MODE", "on").strip().lower()

# ---------- 检索参数 ----------
RETRIEVE_TOP_K = int(os.getenv("RETRIEVE_TOP_K", "5"))
RETRIEVE_MIN_SCORE = float(os.getenv("RETRIEVE_MIN_SCORE", "0.15"))

MAX_REFLECT_RETRY = 2


def llm_available() -> bool:
    """是否可调用大模型。OFFLINE_MODE=on 时强制离线。"""
    return bool(_OFFLINE_SWITCH == "off" and LLM_AUTHORIZED and LLM_API_KEY
                and 0 < LLM_RESERVE_FEN <= 3000
                and LLM_BASE_URL.rstrip("/") in ("https://api.deepseek.com", "https://api.deepseek.com/v1"))


def embedding_available() -> bool:
    """试用期仅使用本地检索。"""
    return False  # 默认仅运行本地检索


def offline_mode() -> bool:
    return not llm_available()


def retrieve_label() -> str:
    """给前端显示的检索能力说明（只说用户关心的：能查到什么）。"""
    return "制度原文 + 语义检索" if embedding_available() else "制度原文检索"


def mode_label() -> str:
    """给前端显示的运行状态标签。

    界面上不出现"大模型/在线/离线"这类实现细节，只说用户关心的服务能力；
    技术口径保留在 retrieve_label() 与日志里，答辩时按评委问的深挖。
    """
    if not llm_available():
        return f"标准作答（规则引擎 + {retrieve_label()}）"
    return f"增强作答（{retrieve_label()}）"
