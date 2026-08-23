import pandas as pd

from query_rules import filter_merchants


MERCHANTS = pd.DataFrame({
    "merchant_name": ["A", "B", "C", "D"],
    "tier": ["B", "B", "C", "S"],
    "marketing_ratio": [0.20, 0.35, 0.25, 0.05],
    "contribution_margin": [-10, -20, -30, 100],
    "risk_label": ["⚪ 正常", "🔴 高风险：烧钱无贡献", "⚪ 正常", "🟢 明星商家"],
})


def test_loss_query_does_not_implicitly_add_30_percent_filter():
    result, applied = filter_merchants("亏损商家", MERCHANTS)
    assert set(result["merchant_name"]) == {"A", "B", "C"}
    assert all("营销费率" not in item for item in applied)


def test_explicit_marketing_threshold_is_applied():
    result, applied = filter_merchants("B级 营销费率超过30% 的商家", MERCHANTS)
    assert list(result["merchant_name"]) == ["B"]
    assert "营销费率>30.0%" in applied


def test_multiple_tiers_use_or_semantics():
    result, _ = filter_merchants("B级和C级亏损商家", MERCHANTS)
    assert set(result["merchant_name"]) == {"A", "B", "C"}


def test_star_filter():
    result, _ = filter_merchants("S级明星商家", MERCHANTS)
    assert list(result["merchant_name"]) == ["D"]


# ============================================================
# 代码审查后补充：风险标签的缺失值与亏损口径
# ============================================================
import pandas as pd  # noqa: E402

from query_rules import (  # noqa: E402
    LABEL_DATA_ISSUE,
    LABEL_HIGH_RISK,
    LABEL_NORMAL,
    LABEL_STAR,
    LABEL_WARNING,
    risk_label,
)


def _row(**kw):
    base = {
        "marketing_ratio": 0.10,
        "contribution_margin": 1000.0,
        "contribution_margin_rate": 0.25,
        "roas": 6.0,
    }
    base.update(kw)
    return pd.Series(base)


def test_zero_gmv_merchant_is_flagged_not_normal():
    """net_gmv=0 时费率类指标为 NaN，NaN 比较恒为 False，
    旧写法会把"零成交却在投广告"这种最该报警的商家判成⚪正常。"""
    row = _row(marketing_ratio=float("nan"),
               contribution_margin=-5000.0,
               contribution_margin_rate=float("nan"))
    assert risk_label(row) == LABEL_DATA_ISSUE


def test_loss_making_merchant_is_high_risk_even_below_ratio_threshold():
    """贡献毛利为负就是高风险，不能因为营销费率没到 30% 就降级成预警。"""
    row = _row(marketing_ratio=0.28, contribution_margin=-1200.0,
               contribution_margin_rate=-0.03)
    assert risk_label(row) == LABEL_HIGH_RISK


def test_high_spend_negative_margin_is_high_risk():
    row = _row(marketing_ratio=0.35, contribution_margin=-800.0,
               contribution_margin_rate=-0.02)
    assert risk_label(row) == LABEL_HIGH_RISK


def test_thin_margin_with_heavy_spend_is_warning():
    row = _row(marketing_ratio=0.27, contribution_margin=200.0,
               contribution_margin_rate=0.02)
    assert risk_label(row) == LABEL_WARNING


def test_star_merchant_requires_margin_and_roas():
    assert risk_label(_row()) == LABEL_STAR
    # ROAS 缺失不得当成满足条件
    assert risk_label(_row(roas=float("nan"))) == LABEL_NORMAL


def test_data_issue_merchants_can_be_queried():
    merchants = pd.DataFrame({
        "tier": ["B", "C"],
        "marketing_ratio": [0.1, 0.1],
        "contribution_margin": [100.0, -100.0],
        "risk_label": [LABEL_NORMAL, LABEL_DATA_ISSUE],
    })
    from query_rules import filter_merchants
    result, applied = filter_merchants("有哪些数据异常商家", merchants)
    assert len(result) == 1
    assert "数据异常商家" in applied
