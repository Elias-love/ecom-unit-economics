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
