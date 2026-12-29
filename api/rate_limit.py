# -*- coding: utf-8 -*-
"""进程内滑动窗口限流（CR-08：匿名聊天 10 次/分钟/IP）。

本机/离线/单进程演示够用；多副本部署时换成 Redis 计数器即可（不引入新依赖）。
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque

log = logging.getLogger("campus_api.rate_limit")

_LOCK = threading.Lock()
_BUCKETS: dict[str, deque[float]] = {}
# 桶数量上限：key 里含客户端可控片段（匿名用 IP，登录锁定用 '{username}:{ip}'），
# 攻击者换着用户名打登录接口就能无限往字典里塞 key —— 内存无界增长直到 OOM。
# 这与"限流防止暴力破解"的初衷恰好相反：限流本身成了放大攻击面。
MAX_KEYS = 10_000


def _prune_locked(now: float, window_seconds: float) -> None:
    """超限时整体清空（带锁调用）。

    刻意选"整桶清空"而不是 LRU/逐条淘汰：本模块是单进程演示级实现，
    正确性优先级低于可预测性——清空的代价是"这一瞬间所有窗口重置"（限流短暂变宽松），
    而 LRU 的代价是"淘汰哪一条"变成攻击者可推测的行为，反而更容易被定向打穿。
    因此清空时必须留一条 warning，运维能从日志里看到这件事发生过。
    """
    count = len(_BUCKETS)
    _BUCKETS.clear()
    log.warning(
        "限流桶数量达到上限 %d（实际 %d），已整体清空；若频繁出现说明存在大量唯一 key，"
        "请检查是否为撞库/爬取，并考虑换 Redis 计数器",
        MAX_KEYS, count,
    )


def _bucket_locked(key: str, now: float, window_seconds: float) -> deque[float]:
    bucket = _BUCKETS.get(key)
    if bucket is None:
        if len(_BUCKETS) >= MAX_KEYS:
            _prune_locked(now, window_seconds)
        bucket = deque()
        _BUCKETS[key] = bucket
    while bucket and now - bucket[0] >= window_seconds:
        bucket.popleft()
    return bucket


def hit(key: str, limit: int, window_seconds: float) -> bool:
    """记一次请求；返回 True 表示放行，False 表示超限。"""
    now = time.monotonic()
    with _LOCK:
        bucket = _bucket_locked(key, now, window_seconds)
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True


def remaining(key: str, limit: int, window_seconds: float) -> int:
    now = time.monotonic()
    with _LOCK:
        bucket = _bucket_locked(key, now, window_seconds)
        return max(0, limit - len(bucket))


def clear(key: str) -> None:
    """清除单个 key 的计数（登录成功后清零失败计数用）。

    没有这个函数的话，同一 (账号, IP) 连续成功登录 5 次也会被锁——
    锁定计数必须只反映"失败"，成功登录要把窗口重置。
    """
    with _LOCK:
        _BUCKETS.pop(key, None)


def registered_keys() -> int:
    """当前桶数量（测试/可观测性用）。"""
    with _LOCK:
        return len(_BUCKETS)


def reset() -> None:
    """清空所有桶（测试 fixture 用）。"""
    with _LOCK:
        _BUCKETS.clear()
