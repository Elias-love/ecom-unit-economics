"""冒烟测试：数据生成 + 核心指标 SQL 的正确性与业务规律。

在临时目录生成一份数据，验证：
  - 三张表结构/行数正确
  - 贡献毛利瀑布口径自洽（贡献毛利 = 净GMV − 成本 − 佣金 − 营销费）
  - 植入的业务规律成立（超级推荐对 B/C 的 ROAS 明显偏低、B/C 存在亏损尾部）
"""

import os
import sys
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import setup_data


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    d = tmp_path_factory.mktemp("db")
    cwd = os.getcwd()
    os.chdir(d)          # setup_data.main() 在 cwd 写出 ecom_unit_econ.duckdb
    try:
        setup_data.main()
        db = d / setup_data.DB
    finally:
        os.chdir(cwd)
    c = duckdb.connect(str(db), read_only=True)
    yield c
    c.close()


def test_tables_exist_and_sized(con):
    tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
    assert {"dim_merchant", "dws_merchant_order_1d", "dws_merchant_ad_1d"} <= tables
    assert con.execute("SELECT COUNT(*) FROM dim_merchant").fetchone()[0] == 100
    # 100 商家 × 92 天
    assert con.execute("SELECT COUNT(*) FROM dws_merchant_order_1d").fetchone()[0] == 100 * 92


def test_tier_distribution(con):
    dist = dict(con.execute(
        "SELECT tier, COUNT(*) FROM dim_merchant GROUP BY tier").fetchall())
    assert dist == {"S": 10, "A": 20, "B": 35, "C": 35}


def _merchant_summary(con):
    return con.execute("""
        WITH o AS (
            SELECT merchant_id, SUM(gmv - refund_amt) net,
                   SUM(cost_price) total_cost,
                   SUM((gmv - refund_amt) * commission_rate) comm
            FROM dws_merchant_order_1d GROUP BY 1),
             a AS (SELECT merchant_id, SUM(spend_amt) spend
                   FROM dws_merchant_ad_1d GROUP BY 1)
        SELECT d.tier, o.net,
               o.net - o.total_cost - o.comm - COALESCE(a.spend, 0) AS cm
        FROM dim_merchant d JOIN o USING(merchant_id)
        LEFT JOIN a USING(merchant_id)
    """).df()


def test_contribution_margin_waterfall_consistent(con):
    # 贡献毛利率 = 贡献毛利 / 净GMV，应在合理区间（整体为正）
    df = _merchant_summary(con)
    overall = df.cm.sum() / df.net.sum()
    assert 0.05 < overall < 0.30


def test_bc_has_loss_tail(con):
    # 植入规律：B/C 存在贡献毛利为负的尾部（当前种子下约 13%，断言放宽到 5%~35% 容纳种子变化）
    df = _merchant_summary(con)
    bc = df[df.tier.isin(["B", "C"])]
    neg_ratio = (bc.cm < 0).mean()
    assert 0.05 < neg_ratio < 0.35


def test_super_recommend_roas_lower_for_bc(con):
    # 植入规律：超级推荐对 B/C 的 ROAS 明显低于直通车
    roas = dict(con.execute("""
        SELECT a.channel, ROUND(SUM(a.ad_gmv) / SUM(a.spend_amt), 2)
        FROM dws_merchant_ad_1d a JOIN dim_merchant d USING(merchant_id)
        WHERE d.tier IN ('B', 'C') GROUP BY 1
    """).fetchall())
    assert roas["超级推荐"] < roas["直通车"]
    assert roas["超级推荐"] < 2.5  # 低效渠道


def test_no_negative_spend_or_gmv(con):
    # 数据质量：无负数花费/GMV
    assert con.execute(
        "SELECT COUNT(*) FROM dws_merchant_ad_1d WHERE spend_amt < 0").fetchone()[0] == 0
    assert con.execute(
        "SELECT COUNT(*) FROM dws_merchant_order_1d WHERE gmv < 0").fetchone()[0] == 0
