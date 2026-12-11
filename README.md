# R2E-Alpha：A股日频智能投研交易辅助系统

> Research to Execution + Strategy Plugin System

本系统融合**巴菲特价值投资、机构/主力资金交叉验证、景气成长预期差、基本面多因子复合**四类思路，输出可解释、可审计、可手动录入同花顺的条件单参数。

**重要声明**：本系统不是自动交易系统，也不是荐股机器。它只做投研辅助，不构成投资建议、不承诺收益、不直接下单。资金流信号只能作为验证证据，**永远不能单独开仓**。所有条件单必须人工复核。

---

## 一、核心原则

> 基本面定方向，估值定安全边际，景气度定弹性，资金行为做验证，量化信号定执行，风控决定能不能交易。

优先级从高到低：

1. 真实账户台账 → 2. 全局风控 → 3. 多因子研究评分 → 4. 估值与安全边际 → 5. 景气成长 → 6. 资金交叉验证 → 7. 信号统计 → 8. LLM 解释与复盘。

---

## 二、系统架构

```text
用户交互层   CLI / 本地 Web 仪表盘 / 单文件 HTML 日报 / 条件单输出
账户台账层   真实持仓 / 可用现金 / 成交记录 / 条件单状态回填 / 回撤跟踪
Agent 编排层 策略调度 → 投资总监 → 风控官 → 复盘进化 → 证据校验器
策略插件层   巴菲特价值 / 机构资金验证 / 景气成长 / 多因子复合
研究决策层   研究行构造 → 排雷 → 因子打分 → 四策略评分融合
交易执行层   信号统计 / Wilson 下界 / 盈亏比 / 条件单生成
数据层       a-stock-data / akshare / mootdx 等数据源 + 缓存
存储层       DuckDB PIT 仓库（按首次可用日对齐，禁止未来函数）
```

数据流：`数据层 → PIT 仓库 → 策略插件 → 全局风控 → 条件单 → 成交上报 → 复盘迭代`。

---

## 三、快速开始

要求 Python ≥ 3.9。

```bash
python -m pip install -e .                 # 基础依赖
python -m pip install -e '.[dev]'          # 含 pytest
python -m astockagent health               # 数据源自检（联网）
python -m astockagent newcomer             # 查看当前阶段与样本就绪度
python -m astockagent review --codes 600519,300750   # 无样本也能做近 30 日复盘
```

### 首次使用：从零持仓生成模拟条件单

```bash
python -m astockagent first-day --codes 600519,000001 --cash 1000000 \
  --date 2026-12-11 --next-date 2026-12-12 --output first_day.html
```

`first-day` 会跳过统计门槛（30 样本 / Wilson / 盈亏比），但**黑名单、仓位、行业、回撤、流动性等硬风控照常执行**，输出明确标记为 `paper_candidate`，禁止直接实盘录入。

### 启动可视化控制台

```bash
python -m astockagent account init --cash 1000000
python -m astockagent web --account-json .cache/astockagent/account.json --port 8765
```

浏览器打开 `http://127.0.0.1:8765`。控制台提供：

- 策略信号卡与四策略评分对比图（原生 Canvas，无 CDN）；
- 条件单候选、条件单台账状态（pending / filled / canceled）；
- 账户快照、持仓明细与页面内成交上报；
- 观察池、资金预警、Agent 结论、样本进度、新手引导与近 30 日复盘；
- 顶部「配置中心」按钮进入可视化配置页，修改后即时作用于评分与风控。

### 配置中心（智能化配置）

打开 `http://127.0.0.1:8765/config`，按后端 schema 动态渲染四类配置：

1. **全局风控**：单票/行业仓位、策略仓位上限、回撤警戒/熔断、样本数、Wilson、盈亏比、流动性、最低置信分；
2. **四策略融合权重**：可一键切换「稳健防守 / 均衡默认 / 成长进取」模板；
3. **策略内部因子权重**：价值、成长、资金验证、多因子的分项权重；
4. **运行参数与 LLM**：默认标的池、交易日、资金、报告期、模型名与接口地址。

页面会实时校验并给出提示：权重合计是否接近 1、资金权重是否越界、熔断线是否低于警戒线、样本门槛是否过松等。违反核心原则（资金权重高于主策略或超过 0.20）的配置会被拒绝保存。**API Key 不写入配置文件**，仅从环境变量 `OPENAI_API_KEY` 读取。

配置文件默认位于 `.cache/astockagent/config.json`，也可通过 `--config` 指定：

```bash
python -m astockagent config show                 # 查看当前配置
python -m astockagent config validate             # 规则校验
python -m astockagent config preset --name balanced --config my.json
python -m astockagent run --codes 600519 --date 2026-12-11 --config my.json
```

所有命令行入口（运行日报、HTML 报告、首日模拟、Web 控制台）共享同一份配置。

### 每日闭环

```bash
# 1) 上报昨日成交（同时回填对应的待成交条件单）
python -m astockagent account fill --code 600519 --direction buy \
  --quantity 100 --price 1500 --date 2026-12-11 --industry 食品饮料

# 2) 更新数据后生成当日投研日报（联网）
python -m astockagent run --codes 600519,000001 --date 2026-12-12 \
  --account-json .cache/astockagent/account.json --output report.md

# 3) 生成单文件 HTML 图表日报
python -m astockagent html --codes 600519,000001 --date 2026-12-12 \
  --account-json .cache/astockagent/account.json --output report.html

# 4) 平仓后上报结果，沉淀胜率与盈亏比样本
python -m astockagent settle --code 600519 --strategy multi_factor \
  --date 2026-12-12 --entry 1500 --exit 1580 --days 6
```

---

## 四、命令一览

| 命令 | 作用 |
|---|---|
| `health` | 数据源连通性自检 |
| `fund-holding --period 2026-Q2` | 公募持仓 PIT 查询并落库 |
| `daily --input rows.json --date ...` | 由研究行 JSON 生成日报（离线） |
| `run --codes ... --date ...` | 汇聚真实数据源并生成日报（联网） |
| `html` / `first-day` | 单文件 HTML 日报 / 首日模拟条件单 |
| `account init/show/fill` | 台账初始化、快照查看、成交上报 |
| `config show/validate/preset` | 配置查看、规则校验、模板应用 |
| `settle` | 上报信号盈亏结果，累计样本 |
| `cold-start` | 生成带成本的 PIT 回测冷启动样本 |
| `review` | 最近 30 个交易日复盘（无需真实成交） |
| `newcomer` | 新手阶段与样本就绪度检查 |
| `web` | 启动本地可视化控制台 |

查看完整参数：`python -m astockagent <命令> --help`。

---

## 五、策略插件

所有插件遵守统一输出：策略 ID、核心论点、入场/出场规则、黑名单、风险约束、数据依赖、天然缺陷、执行模式，并输出 0-1 的分数与置信分。

| 策略 | 用途 | 关键打分 | 典型仓位 |
|---|---|---|---|
| 巴菲特价值 `buffett_value` | 保底稳健仓 | ROE 30%、FCF 25%、安全边际 25%、股息 10%、治理 10% | 8%-10%，1-3 年 |
| 景气成长 `growth_momentum` | 主力成长仓 | 营收/扣非 50%、毛利率 15%、PEG 15%、预期与持仓 20% | 3%-6%，3-12 个月 |
| 机构资金 `institutional_flow` | **仅验证，不单独开仓** | 长线持仓 25%、北向/龙虎 20%、席位 15%、大宗 20%、量价 20% | 0 |
| 多因子复合 `multi_factor` | 主候选池 | 质量 30%、估值 25%、景气 25%、资金 10%、技术风险 10% | 6%-8% |

融合权重：多因子 0.40、成长 0.25、价值 0.20、资金 0.15。

**反假信号机制**：高位放量 ×0.6、单日脉冲 ×0.6、游资主导 ×0.5、基本面不匹配 ×0.4、监管异动 ×0.2；出货特征直接风控否决。北向数据自 2024-08 后个股级不可靠，系统在证据不足时留空，绝不伪造个股信号。

---

## 六、全局风控（拥有最高否决权）

| 项目 | 默认阈值 |
|---|---:|
| 单票最大仓位 | 20%（价值 10%、成长 7%） |
| 单行业最大仓位 | 30% |
| 账户回撤警戒 / 熔断 | -8% / -12% |
| 单日新增条件单 | ≤ 3 条 |
| 最小信号样本 | ≥ 30 |
| Wilson 胜率下界 | ≥ 50% |
| 盈亏比 | ≥ 1.30 |
| 委托金额 / 个股成交额 | ≤ 1% |

任一硬规则不满足即降级为观察池，禁止生成开仓条件单；策略自身参数更严格时取更严格者。示例样本不足、仅有回测样本时，置信分封顶并将仓位减半。

---

## 七、PIT 与回测约束

- 公募持仓按**公告日**对齐，禁止用报告期充当可用日（如 2026-Q3 报告期 9/30、公告日 10/25，10/25 前不可使用）。
- 龙虎榜盘后披露，T 日数据只可用于 T+1 决策。
- 北向日频数据用于次日决策，需多周期平滑，不冒充长线机构。
- 每个策略单独回测并归因；指标包含年化、最大回撤、夏普、卡玛、胜率、盈亏比、持仓周期、成本/滑点、样本内外差异、Rank IC 与资金增强前后对比。

---

## 八、LLM 使用边界

设置 `OPENAI_API_KEY`（可选 `OPENAI_BASE_URL`、`OPENAI_MODEL`）后，Agent 节点会用模型做解释与复盘；未配置时自动使用确定性模板，功能不受影响。

LLM **只能**基于工具层数据解释，禁止编造价格、财务指标、资金流、胜率与置信区间，禁止绕过风控或直接输出买入指令。所有模型输出经过证据白名单校验（形如 `[EV:600519:composite]`）。

---

## 九、目录结构

```text
astockagent/
  account/      账户台账、成交上报
  agents/       策略调度、投资总监、风控官、复盘节点
  backtest/     样本评估、冷启动、30 日复盘
  datasource/   数据路由、PIT 映射、公募持仓、上游 SKILL
  guides/       新手引导
  orchestrator/ 研究行汇聚、每日编排、日报渲染
  prompts.py    LLM 反编造提示
  risk/         独立风控 Agent
  signals/      条件单生成
  storage/      DuckDB 表结构与 PIT 仓库
  strategies/   四大策略插件与融合
  web/          仪表盘、HTML 日报、复盘报告
tests/          42 项离线测试（全 mock，不联网）
third_party/    a-stock-data（数据端点）、mootdxPlus（通达信协议）
```

---

## 十、测试与免责声明

```bash
python -m pytest -q
```

A 股不存在稳定盈利的万能策略。系统会随市场阶段失效、数据会滞后、模型会犯错。请把它当作**研究记录与纪律工具**，而不是收益承诺。实盘前必须自行核实数据、理解信号逻辑，并遵守程序化交易相关监管要求。

`third_party/` 中的上游代码版权归各自作者所有：a-stock-data 为 Apache-2.0，mootdxPlus 声明仅用于学习交流，请勿用于商业目的。本项目主代码见 [LICENSE](LICENSE)。
