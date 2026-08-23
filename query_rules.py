"""可审计的自然语言规则查询。

这不是 NL2SQL/LLM：它只把明确支持的中文条件映射为 DataFrame 过滤，
并返回解析结果供界面展示，避免用户误以为系统理解了任意问题。
"""

from __future__ import annotations

import re

import pandas as pd


# 风险标签常量：看板、规则查询和测试共用同一套字面量，避免三处各写一遍 emoji
LABEL_HIGH_RISK = "🔴 高风险：烧钱无贡献"
LABEL_WARNING = "🟡 预警：利润空间薄"
LABEL_STAR = "🟢 明星商家"
LABEL_NORMAL = "⚪ 正常"
LABEL_DATA_ISSUE = "⚠️ 数据异常：无有效 GMV"


def risk_label(row) -> str:
    """按贡献毛利口径给商家打风险标签。

    先判缺失再判阈值：net_gmv 为 0 时 marketing_ratio / contribution_margin_rate
    都是 NaN，而 NaN 参与任何比较都返回 False，旧写法会让"零成交却在投广告"
    这种最该报警的商家一路落到"⚪ 正常"。
    """
    ratio = row.marketing_ratio
    cm = row.contribution_margin
    cm_rate = row.contribution_margin_rate
    if pd.isna(ratio) or pd.isna(cm_rate):
        return LABEL_DATA_ISSUE
    if ratio > 0.30 and cm < 0:
        return LABEL_HIGH_RISK
    # 亏损商家即便营销费率没到 30%，也不能只算"利润空间薄"
    if cm < 0:
        return LABEL_HIGH_RISK
    if ratio > 0.25 and cm_rate < 0.05:
        return LABEL_WARNING
    roas = row.roas
    if cm_rate > 0.20 and (0 if pd.isna(roas) else roas) > 5:
        return LABEL_STAR
    return LABEL_NORMAL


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
        result = result[result["risk_label"] == LABEL_STAR]
        applied.append("明星商家")
    elif "高风险" in question:
        result = result[result["risk_label"] == LABEL_HIGH_RISK]
        applied.append("高风险商家")
    elif "预警" in question:
        result = result[result["risk_label"] == LABEL_WARNING]
        applied.append("预警商家")
    elif "数据异常" in question or "无效" in question:
        result = result[result["risk_label"] == LABEL_DATA_ISSUE]
        applied.append("数据异常商家")

    return result, applied
