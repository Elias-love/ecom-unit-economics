# ecom-unit-economics｜电商商家投入产出与单位经济学分析

[![tests](https://github.com/Elias-love/ecom-unit-economics/actions/workflows/tests.yml/badge.svg)](https://github.com/Elias-love/ecom-unit-economics/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![DuckDB](https://img.shields.io/badge/DuckDB-SQL-yellow)
![Streamlit](https://img.shields.io/badge/Streamlit-dashboard-red)
![License](https://img.shields.io/badge/license-MIT-green)

> 围绕"**GMV 增长但利润停滞**"这一经营问题，用单位经济学（Unit Economics）拆解 100 家电商商家的投入产出，定位结构性亏损，并输出可执行的经营建议。SQL 建模 + 指标体系 + BI 看板 + 可审计的自然语言规则查询。

**全部为脚本生成的虚构数据（`setup_data.py`，固定随机种子可复现），与任何真实企业无关。**

## 解决什么问题

平台/品牌方常见困境：整体 GMV 在涨，利润却不动。用"看总量"回答不了"钱亏在哪、谁在烧钱、要不要继续投"。本项目用**贡献毛利（contribution margin）**穿透到商家级，把"增长"和"赚钱"分开看。

## 指标体系（商家损益视角）

```
GMV
 └─ 净GMV (net_gmv)          = GMV − 退款            ← 一切计算的基础
     └─ 毛利 (gross_margin)  = 净GMV − 销售成本 − 平台佣金 ← 扣营销前的利润
         └─ 贡献毛利          = 毛利 − 营销费用         ← ⭐ 核心：这个商家值不值得投
             └─ 贡献毛利率    = 贡献毛利 / 净GMV
```

配套指标：退款率、营销费率（营销费/净GMV）、ROAS（广告归因GMV/广告花费）。佣金和销售成本均按净GMV口径；退款商品假设退回库存。若实际存在不退货/报废，应另列退货损失。ROAS 按总量之比而非商家均值。

## 数据模型

三张 DWS/DIM 表（模拟数仓分层）：

| 表 | 粒度 | 关键字段 |
|----|------|---------|
| `dim_merchant` | 商家 | tier(S/A/B/C)、is_brand、region |
| `dws_merchant_order_1d` | 商家 × 天 | gmv、refund_amt、cost_price、commission_rate、order_cnt |
| `dws_merchant_ad_1d` | 商家 × 天 × 渠道 | channel(直通车/超级推荐)、spend_amt、impression、click、ad_gmv |

100 家商家 × 92 天（2026-03 ~ 05），约 9200 条订单、8300 条广告记录。

## 核心发现（基于模拟数据）

- **约 13% 的 B/C 级商家贡献毛利为负**——GMV 在跑，但扣掉营销后实际亏钱
- **低效渠道结构性烧钱**：「超级推荐」对 B/C 商家 ROAS 仅 1.8~2.0，远低于「直通车」（3.0~3.6）和 S/A 级（5~7.5），而 B/C 却把 60~70% 广告预算压在这个渠道
- **建议**：① 设营销费率预警线（>30% 且贡献毛利为负即高风险）；② 将低效渠道预算向直通车/头部商家迁移；③ 续约谈判引入"贡献毛利率"而非只看 GMV

## SQL 设计要点

- **CTE 分步聚合**：订单侧、广告侧各自先按商家聚合，再 JOIN——"**先聚合再 JOIN**"规避多对多导致的数据膨胀
- **除零与缺失处理**：`NULLIF` 防除零（ROAS、费率）、`COALESCE` 补齐无广告商家的花费为 0
- **口径一致性**：贡献毛利率的分子分母口径统一到净GMV

## 快速开始

```bash
pip install -r requirements.txt
python setup_data.py        # 生成虚构数仓 ecom_unit_econ.duckdb
streamlit run app.py        # 打开 http://localhost:8501
```

看板包含：KPI 卡片、Tier×渠道 ROAS 热力图、各层级贡献毛利率箱线图、风险/明星商家明细、月度趋势，以及一个**自然语言规则查询**。侧边栏 Tier 筛选会一致作用于 KPI、分布、渠道和趋势，避免不同图表口径不一致。

规则查询只支持明确披露的条件（层级、营销费率阈值、亏损、风险/明星标签），并在界面展示实际应用的过滤条件；它不是任意 NL2SQL。若接入 LLM，推荐让模型只解析“指标、主体、时间、筛选条件”，再映射到治理过的指标语义层，而不是直接执行自由 SQL。

> ROAS 是平台归因口径，不等同于广告的增量因果贡献；跨渠道归因可能重叠。本项目用它做预算诊断，不把它表述为因果实验结论。

## 技术栈

DuckDB（分析型 SQL）· Streamlit + Plotly（交互看板）· pandas / numpy（数据生成）

## 说明

个人自主项目，用于演示 SQL 数据建模、指标口径治理、经营分析与数据产品化能力。数据为虚构，业务规律由生成脚本刻意植入以供分析验证，因此项目结论不能外推为真实行业结论。

## License

MIT
