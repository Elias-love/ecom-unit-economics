"""
app.py —— 电商商家投入产出分析 · Streamlit 看板
数据源：ecom_unit_econ.duckdb（先运行 `python setup_data.py` 生成）

用法（Mac 终端）：
    pip install -r requirements.txt
    python setup_data.py            # 生成模拟数仓
    streamlit run app.py            # 打开 http://localhost:8501
"""
import duckdb
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

DB = "ecom_unit_econ.duckdb"
st.set_page_config(page_title="电商商家投入产出分析", layout="wide")


# ---------- 数据层：所有查询集中在这里（也方便你练 SQL） ----------
@st.cache_resource
def get_con():
    return duckdb.connect(DB, read_only=True)


con = get_con()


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
    df = con.execute(sql).df()

    def label(r):
        if r.marketing_ratio > 0.30 and r.contribution_margin < 0:
            return "🔴 高风险：烧钱无贡献"
        if r.marketing_ratio > 0.25 and r.contribution_margin_rate < 0.05:
            return "🟡 预警：利润空间薄"
        if r.contribution_margin_rate > 0.20 and (r.roas or 0) > 5:
            return "🟢 明星商家"
        return "⚪ 正常"

    df["risk_label"] = df.apply(label, axis=1)
    return df


@st.cache_data
def load_tier_channel() -> pd.DataFrame:
    return con.execute("""
        SELECT d.tier, a.channel,
            COUNT(DISTINCT a.merchant_id)                  AS merchant_cnt,
            SUM(a.spend_amt)                               AS total_spend,
            ROUND(SUM(a.ad_gmv) / NULLIF(SUM(a.spend_amt), 0), 2) AS roas
        FROM dws_merchant_ad_1d a
        JOIN dim_merchant d ON a.merchant_id = d.merchant_id
        GROUP BY d.tier, a.channel
    """).df()


@st.cache_data
def load_monthly_trend() -> pd.DataFrame:
    return con.execute("""
        WITH o AS (
            SELECT date_trunc('month', dt) AS mon,
                SUM(gmv - refund_amt) AS net_gmv,
                SUM(cost_price) AS total_cost,
                SUM((gmv - refund_amt) * commission_rate) AS comm
            FROM dws_merchant_order_1d GROUP BY 1
        ),
        ad AS (
            SELECT date_trunc('month', dt) AS mon, SUM(spend_amt) AS spend
            FROM dws_merchant_ad_1d GROUP BY 1
        )
        SELECT o.mon,
            ROUND((o.net_gmv - o.total_cost - o.comm - ad.spend) / o.net_gmv, 4) AS 贡献毛利率,
            ROUND(ad.spend / o.net_gmv, 4) AS 营销费率
        FROM o JOIN ad ON o.mon = ad.mon ORDER BY o.mon
    """).df()


# ---------- 页面 ----------
st.title("📊 电商商家投入产出与单位经济学分析")
st.caption("个人自主项目 · 模拟数据 · 演示 SQL + 指标体系 + BI + AI 取数的端到端能力")

merchant = load_merchant_summary()

# 侧边栏筛选
st.sidebar.header("筛选")
sel_tiers = st.sidebar.multiselect(
    "商家层级", options=["S", "A", "B", "C"], default=["S", "A", "B", "C"])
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
    pivot = tc.pivot(index="channel", columns="tier", values="roas")[["S", "A", "B", "C"]]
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
trend = load_monthly_trend()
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

# ===== 5. AI 取数（演示）=====
# —— 你的差异化在这里 ——
# 下面是一个"自然语言问数"的最小演示：用简单规则把中文问题翻译成对 DataFrame 的过滤。
# 真正的产品里，这里应替换为一次 LLM 调用（NL2SQL）：把用户问题 + 表结构发给大模型，
# 让它生成 SQL，再到 DuckDB 执行。可参考：
#   client.messages.create(model="claude-...", messages=[{"role":"user",
#       "content": f"表结构:{schema}\n问题:{q}\n只输出 DuckDB SQL"}])
st.subheader("💬 AI 取数（演示）")
st.caption("演示：用一句话查数据。当前为规则版 demo，真实版本可替换为 LLM 生成 SQL（NL2SQL）。")
q = st.text_input("试试问：B级 营销费率超过30% 亏损商家 / S级 明星商家",
                  value="B级 营销费率超过30% 的亏损商家")
if q:
    res = merchant.copy()
    if "S级" in q: res = res[res.tier == "S"]
    if "A级" in q: res = res[res.tier == "A"]
    if "B级" in q: res = res[res.tier == "B"]
    if "C级" in q: res = res[res.tier == "C"]
    if "30%" in q or "亏损" in q:
        res = res[res.marketing_ratio > 0.30]
    if "亏损" in q:
        res = res[res.contribution_margin < 0]
    if "明星" in q:
        res = res[res.risk_label.str.startswith("🟢")]
    st.write(f"命中 **{len(res)}** 个商家，合计贡献毛利 **¥{res.contribution_margin.sum():,.0f}**")
    st.dataframe(res[["merchant_name", "tier", "net_gmv", "marketing_ratio",
                      "contribution_margin", "risk_label"]], use_container_width=True)