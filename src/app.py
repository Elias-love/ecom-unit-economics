"""
app.py —— 电商商家投入产出分析 · Streamlit 看板
数据源：ecom_unit_econ.duckdb（先运行 `python src/setup_data.py` 生成）

用法（Mac 终端）：
    pip install -r requirements.txt
    python src/setup_data.py        # 生成模拟数仓（写在仓库根）
    streamlit run src/app.py        # 打开 http://localhost:8501
"""
import threading

import duckdb
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from query_rules import filter_merchants, risk_label

DB = "ecom_unit_econ.duckdb"
st.set_page_config(page_title="电商商家投入产出分析", layout="wide")


# ---------- 数据层：所有查询集中在这里（也方便你练 SQL） ----------
@st.cache_resource
def get_con():
    """全局只读连接。

    @st.cache_resource 的对象在所有会话/线程间共享，而 DuckDB 的 Python
    Connection 不是线程安全的：多个会话同时 execute 会互相踩到游标。
    因此所有查询统一走 run_sql()，由一把锁串行化。
    """
    return duckdb.connect(DB, read_only=True)


@st.cache_resource
def get_con_lock():
    return threading.Lock()


con = get_con()


def run_sql(sql: str, params: list | None = None) -> pd.DataFrame:
    """串行执行只读查询并返回 DataFrame。所有取数都必须经过这里。"""
    with get_con_lock():
        cursor = con.execute(sql, params) if params else con.execute(sql)
        return cursor.df()


@st.cache_data
def load_merchant_summary() -> pd.DataFrame:
    """每个商家的财务汇总——核心指标都在这一步算出来。"""
    sql = """
    WITH order_base AS (
        SELECT merchant_id,
            SUM(gmv)                                   AS total_gmv,
            SUM(gmv - refund_amt)                      AS net_gmv,
            SUM(cost_price)                            AS total_cost,
            SUM((gmv - refund_amt) * commission_rate)  AS total_commission,
            SUM(order_cnt)                             AS total_orders,
            ROUND(SUM(refund_amt) / NULLIF(SUM(gmv), 0), 4) AS refund_rate
        FROM dws_merchant_order_1d
        GROUP BY merchant_id
    ),
    ad_base AS (
        SELECT merchant_id,
            SUM(spend_amt) AS total_spend,
            SUM(ad_gmv)    AS total_ad_gmv
        FROM dws_merchant_ad_1d
        GROUP BY merchant_id
    )
    SELECT
        d.merchant_id, d.merchant_name, d.tier, d.is_brand, d.region,
        o.net_gmv, o.refund_rate, o.total_orders,
        COALESCE(a.total_spend, 0)                                   AS marketing_spend,
        o.net_gmv - o.total_cost - o.total_commission               AS gross_margin,
        o.net_gmv - o.total_cost - o.total_commission
            - COALESCE(a.total_spend, 0)                            AS contribution_margin,
        ROUND(COALESCE(a.total_spend, 0) / NULLIF(o.net_gmv, 0), 4) AS marketing_ratio,
        ROUND(COALESCE(a.total_ad_gmv, 0)
              / NULLIF(a.total_spend, 0), 2)                        AS roas,
        ROUND((o.net_gmv - o.total_cost - o.total_commission
               - COALESCE(a.total_spend, 0))
              / NULLIF(o.net_gmv, 0), 4)                            AS contribution_margin_rate
    FROM dim_merchant d
    JOIN order_base o ON d.merchant_id = o.merchant_id
    LEFT JOIN ad_base a ON d.merchant_id = a.merchant_id
    """
    df = run_sql(sql)
    # 标签规则放在 query_rules 里与规则查询共用，避免看板和查询两套口径。
    df["risk_label"] = df.apply(risk_label, axis=1)
    return df


@st.cache_data
def load_tier_channel() -> pd.DataFrame:
    return run_sql("""
        SELECT d.tier, a.channel,
            COUNT(DISTINCT a.merchant_id)                  AS merchant_cnt,
            SUM(a.spend_amt)                               AS total_spend,
            ROUND(SUM(a.ad_gmv) / NULLIF(SUM(a.spend_amt), 0), 2) AS roas
        FROM dws_merchant_ad_1d a
        JOIN dim_merchant d ON a.merchant_id = d.merchant_id
        GROUP BY d.tier, a.channel
    """)


@st.cache_data
def load_monthly_trend(tiers: tuple[str, ...]) -> pd.DataFrame:
    """月度贡献毛利率与营销费率趋势。

    用 LEFT JOIN 而不是 JOIN：某月若完全没有广告投放，内连接会让**整个月**
    从趋势图上消失，看板上表现为断档而不是"营销费率为 0"。
    分母一律加 NULLIF，与本文件其他查询保持同一套除零口径。
    """
    placeholders = ",".join("?" for _ in tiers)
    return run_sql(f"""
        WITH o AS (
            SELECT date_trunc('month', dt) AS mon,
                SUM(gmv - refund_amt) AS net_gmv,
                SUM(cost_price) AS total_cost,
                SUM((gmv - refund_amt) * commission_rate) AS comm
            FROM dws_merchant_order_1d o
            JOIN dim_merchant d ON o.merchant_id = d.merchant_id
            WHERE d.tier IN ({placeholders})
            GROUP BY 1
        ),
        ad AS (
            SELECT date_trunc('month', dt) AS mon, SUM(spend_amt) AS spend
            FROM dws_merchant_ad_1d a
            JOIN dim_merchant d ON a.merchant_id = d.merchant_id
            WHERE d.tier IN ({placeholders})
            GROUP BY 1
        )
        SELECT o.mon,
            ROUND((o.net_gmv - o.total_cost - o.comm - COALESCE(ad.spend, 0))
                  / NULLIF(o.net_gmv, 0), 4) AS 贡献毛利率,
            ROUND(COALESCE(ad.spend, 0) / NULLIF(o.net_gmv, 0), 4) AS 营销费率
        FROM o LEFT JOIN ad ON o.mon = ad.mon ORDER BY o.mon
    """, list(tiers) + list(tiers))


# ---------- 页面 ----------
st.title("📊 电商商家投入产出与单位经济学分析")
st.caption("个人自主项目 · 模拟数据 · SQL + 指标口径治理 + BI + 可审计规则查询")

merchant = load_merchant_summary()

# 侧边栏筛选
st.sidebar.header("筛选")
sel_tiers = st.sidebar.multiselect(
    "商家层级", options=["S", "A", "B", "C"], default=["S", "A", "B", "C"])
if not sel_tiers:
    st.warning("请至少选择一个商家层级。")
    st.stop()
view = merchant[merchant.tier.isin(sel_tiers)]

# ===== 1. KPI 卡片 =====
c1, c2, c3, c4 = st.columns(4)
c1.metric("有效 GMV", f"¥{view.net_gmv.sum()/1e8:.2f} 亿")
c2.metric("营销总费用", f"¥{view.marketing_spend.sum()/1e8:.2f} 亿")
cm_rate = view.contribution_margin.sum() / view.net_gmv.sum() if view.net_gmv.sum() else 0
c3.metric("整体贡献毛利率", f"{cm_rate*100:.1f}%")
n_risk = (view.risk_label.str.startswith("🔴")).sum()
c4.metric("高风险商家数", int(n_risk))

st.divider()

# ===== 2. Tier×渠道效率 + 贡献毛利率分布 =====
left, right = st.columns(2)

with left:
    st.subheader("Tier × 渠道 营销效率（ROAS）")
    tc = load_tier_channel()
    tc = tc[tc["tier"].isin(sel_tiers)]
    pivot = tc.pivot(index="channel", columns="tier", values="roas").reindex(
        columns=sel_tiers
    )
    fig = px.imshow(pivot, text_auto=True, color_continuous_scale="RdYlGn",
                    aspect="auto", labels=dict(color="ROAS"))
    fig.update_layout(height=320, margin=dict(l=10, r=10, t=10, b=10))
    st.plotly_chart(fig, use_container_width=True)
    st.caption("超级推荐对 B/C 级商家的 ROAS 明显低于直通车 → 腰尾部商家的超推预算值得收缩。")

with right:
    st.subheader("各层级 贡献毛利率分布")
    fig2 = px.box(view, x="tier", y="contribution_margin_rate",
                  category_orders={"tier": ["S", "A", "B", "C"]}, points="all",
                  labels={"contribution_margin_rate": "贡献毛利率", "tier": "层级"})
    fig2.add_hline(y=0, line_dash="dash", line_color="red")
    fig2.update_layout(height=320, margin=dict(l=10, r=10, t=10, b=10))
    st.plotly_chart(fig2, use_container_width=True)
    st.caption("红线以下为贡献毛利为负的商家，集中在 B/C 层级。")

st.divider()

# ===== 3. 风险商家明细表 =====
st.subheader("⚠️ 风险与明星商家明细")
risk_only = st.checkbox("只看风险 / 预警商家", value=True)
tbl = view.copy()
if risk_only:
    tbl = tbl[tbl.risk_label.str.startswith(("🔴", "🟡"))]
tbl = tbl[["merchant_name", "tier", "net_gmv", "marketing_spend",
           "marketing_ratio", "contribution_margin", "contribution_margin_rate",
           "roas", "refund_rate", "risk_label"]].sort_values("contribution_margin")
st.dataframe(
    tbl.style.format({
        "net_gmv": "¥{:,.0f}", "marketing_spend": "¥{:,.0f}",
        "contribution_margin": "¥{:,.0f}",
        "marketing_ratio": "{:.1%}", "contribution_margin_rate": "{:.1%}",
        "refund_rate": "{:.1%}", "roas": "{:.2f}",
    }),
    use_container_width=True, height=360,
)

st.divider()

# ===== 4. 月度趋势 =====
st.subheader("月度趋势：贡献毛利率 vs 营销费率")
trend = load_monthly_trend(tuple(sel_tiers))
trend["月份"] = trend["mon"].dt.strftime("%Y-%m")
fig3 = go.Figure()
fig3.add_trace(go.Scatter(x=trend["月份"], y=trend["贡献毛利率"],
                          name="贡献毛利率", mode="lines+markers"))
fig3.add_trace(go.Scatter(x=trend["月份"], y=trend["营销费率"],
                          name="营销费率", mode="lines+markers"))
fig3.update_layout(height=300, yaxis_tickformat=".0%",
                   margin=dict(l=10, r=10, t=10, b=10))
st.plotly_chart(fig3, use_container_width=True)

st.divider()

# ===== 5. 自然语言规则查询（受治理的语义层雏形）=====
st.subheader("💬 自然语言规则查询")
st.caption("当前是可审计的规则解析，不宣称任意 NL2SQL；界面会展示实际应用的筛选条件。")
q = st.text_input("试试问：B级 营销费率超过30% 亏损商家 / S级 明星商家",
                  value="B级 营销费率超过30% 的亏损商家")
if q:
    res, applied = filter_merchants(q, merchant)
    if applied:
        st.caption("已应用条件：" + "；".join(applied))
    else:
        st.warning("未识别到支持的条件，当前返回全量商家；请参考输入框示例。")
    st.write(f"命中 **{len(res)}** 个商家，合计贡献毛利 **¥{res.contribution_margin.sum():,.0f}**")
    st.dataframe(res[["merchant_name", "tier", "net_gmv", "marketing_ratio",
                      "contribution_margin", "risk_label"]], use_container_width=True)
