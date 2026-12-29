# -*- coding: utf-8 -*-
"""轻量 BM25 检索（纯 Python，无第三方依赖）。

为什么不用向量库先上：中文校园文档里"专有名词 + 数字条款"很多，
BM25 对关键词命中和条文编号（第六条、附件1）更稳，且零依赖、可解释；
等拿到 Embedding Key 后可在 vectorstore.py 里叠加向量召回做混合检索。
"""
from __future__ import annotations

import math
import re
from collections import Counter

_WORD_RE = re.compile(r"[a-zA-Z0-9_]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")


def tokenize(text: str) -> list[str]:
    """中文用"单字 + 二元组"，英文/数字按词切，兼顾召回率与零依赖。"""
    text = (text or "").lower()
    tokens = _WORD_RE.findall(text)
    for run in _CJK_RE.findall(text):
        tokens.extend(run)
        tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


class BM25:
    def __init__(self, documents: list[str], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.counts = [Counter(tokenize(d)) for d in documents]
        self.sizes = [sum(c.values()) for c in self.counts]
        self.avgdl = (sum(self.sizes) / len(self.sizes)) if self.sizes else 0.0
        self.n = len(documents)

        df: Counter = Counter()
        for counter in self.counts:
            df.update(counter.keys())
        self.idf = {
            term: math.log(1 + (self.n - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    def scores(self, query: str) -> list[float]:
        if not self.n:
            return []
        q_tokens = tokenize(query)
        results = [0.0] * self.n
        for i, counter in enumerate(self.counts):
            dl = self.sizes[i] or 1
            score = 0.0
            for token in q_tokens:
                tf = counter.get(token, 0)
                if not tf:
                    continue
                idf = self.idf.get(token, 0.0)
                score += idf * (tf * (self.k1 + 1)) / (
                    tf + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1))
                )
            results[i] = score
        return results
