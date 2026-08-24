"""生成电商单位经济学分析的模拟数仓（DuckDB）。

全部为虚构随机数据，用固定随机种子保证可复现。生成三张 DWS/DIM 表：
  dim_merchant           商家维度（层级 S/A/B/C、是否品牌、区域）
  dws_merchant_order_1d  商家订单日汇总（GMV/退款/成本/佣金率/单量）
  dws_merchant_ad_1d     商家广告日汇总（渠道/花费/曝光/点击/广告GMV）

数据刻意植入业务规律，供分析验证：
  - 层级越低（B/C）成本率、退款率越高，营销费率越高
  - 低效渠道「超级推荐」对 B/C 商家 ROAS 明显偏低（结构性烧钱）
  - B/C 存在贡献毛利为负的尾部（当前种子下 9/70，约 13%）

用法：
    pip install duckdb numpy pandas
    python src/setup_data.py        # 在仓库根生成 ecom_unit_econ.duckdb
"""

import numpy as np
import pandas as pd
import duckdb

SEED = 42
DB = "ecom_unit_econ.duckdb"
DATES = pd.date_range("2026-03-01", "2026-05-31", freq="D")
REGIONS = ["华北", "华东", "华南", "华中", "西南", "西北", "东北"]
CHANNELS = ["直通车", "超级推荐"]

# 每层级的经营参数：日均GMV基数、成本率、退款率、营销费率、广告渠道偏好与ROAS
TIER_PARAMS = {
    #        gmv_base  cost_r  refund_r  mkt_ratio  ad_days_p  roas_直通车  roas_超推
    "S": dict(gmv=52000, cost=0.60, refund=0.03, mkt=0.06, adp=0.55, roas_zt=7.5, roas_ct=5.0),
    "A": dict(gmv=26000, cost=0.64, refund=0.05, mkt=0.10, adp=0.50, roas_zt=6.0, roas_ct=4.2),
    "B": dict(gmv=12000, cost=0.67, refund=0.07, mkt=0.15, adp=0.45, roas_zt=3.6, roas_ct=2.0),
    "C": dict(gmv=6000,  cost=0.70, refund=0.10, mkt=0.13, adp=0.40, roas_zt=3.0, roas_ct=1.8),
}
TIER_DIST = ["S"] * 10 + ["A"] * 20 + ["B"] * 35 + ["C"] * 35  # 100 家


def gen_merchants(rng):
    rows = []
    for i, tier in enumerate(TIER_DIST, start=1):
        mid = f"M{i:04d}"
        rows.append({
            "merchant_id": mid,
            "merchant_name": f"商家_{mid}",
            "tier": tier,
            "is_brand": int(rng.random() < (0.7 if tier in "SA" else 0.3)),
            "region": rng.choice(REGIONS),
        })
    return pd.DataFrame(rows)


def gen_orders(rng, merchants):
    rows = []
    for _, m in merchants.iterrows():
        p = TIER_PARAMS[m.tier]
        # 每个商家一条日曲线，带个体强弱系数
        strength = rng.normal(1.0, 0.25)
        for dt in DATES:
            gmv = max(500, rng.normal(p["gmv"] * strength, p["gmv"] * 0.20))
            refund = gmv * max(0, rng.normal(p["refund"], 0.02))
            # 商家损益视角：退款商品假设可退回库存，因此 COGS 按净GMV计。
            # 若业务上退款不退货/商品报废，应另建退货损失字段，而不是混在 COGS。
            net_gmv = gmv - refund
            cost = net_gmv * min(0.95, rng.normal(p["cost"], 0.03))
            rows.append({
                "merchant_id": m.merchant_id,
                "dt": dt.date(),
                "gmv": round(gmv, 2),
                "refund_amt": round(refund, 2),
                "cost_price": round(cost, 2),
                "commission_rate": round(rng.uniform(0.03, 0.05), 4),
                "order_cnt": int(max(1, gmv / rng.uniform(80, 150))),
            })
    return pd.DataFrame(rows)


def gen_ads(rng, merchants, orders):
    # 以商家净GMV为锚，按营销费率分配广告花费，B/C 更偏向低效的「超级推荐」
    net_by_m = (orders.assign(net=orders.gmv - orders.refund_amt)
                .groupby("merchant_id")["net"].sum())
    rows = []
    for _, m in merchants.iterrows():
        p = TIER_PARAMS[m.tier]
        mkt = p["mkt"]
        # 少数腰尾部商家"增长不惜成本"，营销费率翻倍 → 结构性烧钱、贡献毛利转负（高风险样本）
        if m.tier in ("B", "C") and rng.random() < 0.10:
            mkt *= 2.2
        total_spend = net_by_m[m.merchant_id] * max(0, rng.normal(mkt, 0.03))
        # 渠道预算split：低层级把更多预算压在超级推荐（低ROAS）
        ct_share = {"S": 0.35, "A": 0.4, "B": 0.6, "C": 0.7}[m.tier]
        split = {"超级推荐": ct_share, "直通车": 1 - ct_share}
        for ch in CHANNELS:
            ch_spend_total = total_spend * split[ch]
            roas_base = p["roas_ct"] if ch == "超级推荐" else p["roas_zt"]
            for dt in DATES:
                if rng.random() > p["adp"]:
                    continue
                spend = max(0, rng.normal(ch_spend_total / (len(DATES) * p["adp"]),
                                          ch_spend_total / len(DATES) * 0.5))
                if spend < 1:
                    continue
                roas = max(0.3, rng.normal(roas_base, 0.4))
                impr = int(spend * rng.uniform(30, 45))
                rows.append({
                    "merchant_id": m.merchant_id,
                    "dt": dt.date(),
                    "channel": ch,
                    "spend_amt": round(spend, 2),
                    "impression": impr,
                    "click": int(impr * rng.uniform(0.01, 0.02)),
                    "ad_gmv": round(spend * roas, 2),
                })
    return pd.DataFrame(rows)


def main():
    rng = np.random.default_rng(SEED)
    merchants = gen_merchants(rng)
    orders = gen_orders(rng, merchants)
    ads = gen_ads(rng, merchants, orders)

    con = duckdb.connect(DB)
    for name, df in [("dim_merchant", merchants),
                     ("dws_merchant_order_1d", orders),
                     ("dws_merchant_ad_1d", ads)]:
        con.execute(f"DROP TABLE IF EXISTS {name}")
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM df")
        print(f"  {name}: {len(df)} 行")
    con.close()
    print(f"已生成 {DB}（商家 {len(merchants)} 家，日期 {DATES[0].date()} ~ {DATES[-1].date()}）")


if __name__ == "__main__":
    main()
