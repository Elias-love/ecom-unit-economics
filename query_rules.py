"""可审计的自然语言规则查询。

这不是 NL2SQL/LLM：它只把明确支持的中文条件映射为 DataFrame 过滤，
并返回解析结果供界面展示，避免用户误以为系统理解了任意问题。
"""

from __future__ import annotations

import re

import pandas as pd


def filter_merchants(question: str, merchants: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    result = merchants.copy()
    applied = []

    tiers = re.findall(r"([SABC])级", question.upper())
    if tiers:
        unique_tiers = list(dict.fromkeys(tiers))
        result = result[result["tier"].isin(unique_tiers)]
        applied.append("层级=" + "/".join(unique_tiers))

    threshold = re.search(r"营销费率[^\d]{0,8}(?:超过|大于|高于)?\s*(\d+(?:\.\d+)?)%", question)
    if threshold:
        rate = float(threshold.group(1)) / 100
        result = result[result["marketing_ratio"] > rate]
        applied.append(f"营销费率>{rate:.1%}")

    if "亏损" in question or "负贡献" in question:
        result = result[result["contribution_margin"] < 0]
        applied.append("贡献毛利<0")

    if "明星" in question:
        result = result[result["risk_label"].str.startswith("🟢")]
        applied.append("明星商家")
    elif "高风险" in question:
        result = result[result["risk_label"].str.startswith("🔴")]
        applied.append("高风险商家")
    elif "预警" in question:
        result = result[result["risk_label"].str.startswith("🟡")]
        applied.append("预警商家")

    return result, applied
