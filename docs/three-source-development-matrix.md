# 三源同步开发矩阵

> 适用仓库：`billowy-ai/AShareData`  
> 当前基线：`future` 分支 `4d5e6bd` 之后  
> 本文区分代码适配、离线契约测试和真实数据验收。CI/离线测试不代表数据源已真实验证。

## 1. 开发原则

AShareData 对 TQCenter、AKShare、BaoStock 采用**同步推进、能力如实区分**的策略：

1. 对三源都提供等价数据语义的数据域，尽量同步维护适配器、采集入口、RAW 结构和标准化规则。
2. 对来源独有的数据域，保留来源原生结构，不为了形式上的“三源一致”制造不存在的等价字段或数据。
3. 每个来源独立记录接口、参数、单位、覆盖范围、更新时间、历史能力和已知限制。
4. 不能用一个来源的结果静默填充另一个来源的缺失；补全必须保留 source、时间和 lineage。
5. 数据源的“代码已接入”“离线测试通过”“真实数据验证通过”“业务验收通过”分别记录。
6. Windows TQCenter 真实客户端不可用时，不执行伪造的 live test，也不把 mock/injected callable 测试标成真实验证。
7. GitHub Actions 当前不作为 TQCenter 实际连接测试环境；开发期先积累修改，离线测试可在可用环境运行，真实接入在 Windows 本地执行。

## 2. 共享数据域的三源状态

| 数据域 | TQCenter | AKShare | BaoStock | 同步开发要求 |
|---|---|---|---|---|
| 证券主数据 | 原生列表/单证券信息适配 | 沪深北列表及单证券信息适配 | 单证券/基础信息适配 | 统一证券代码、市场、类型、上市状态；历史状态不能由当前快照推断 |
| 交易日历 | SH 交易日接口，市场范围受限 | 新浪日期列表，只能证明观测到的开市日 | 交易日及开闭市标志 | 三源分别保留来源语义；未知日期不能擅自标记休市 |
| 股票日线 | 原生 get_market_data | Eastmoney 历史日线 | query_history_k_data_plus | 原始未复权数据、单位、停牌缺失语义统一；不把来源复权因子混成自有因子 |
| 指数日线 | 原生 get_market_data | index_zh_hist_em | query_history_k_data_plus | 统一代码映射、单位和日期；保留来源原始字段 |
| 公司行为 | get_divid_factors | CNINFO 历史及明细接口 | 年度分红查询 | 不同接口粒度不同，保留预案/实施/除权语义差异，不强行一行对一行 |
| 指数历史成分 | 指定日期查询候选，待本地验证 | 当前快照 | 指定日期历史快照，覆盖部分指数 | 快照日期和来源更新时间分离；不把当前成分冒充历史 |
| 行业/概念成员 | 通达信板块成员 | 行业/概念列表和成分 | 行业字段能力有限 | taxonomy 独立版本化；历史有效期仅在来源明确提供时填写 |
| 财务 | 专业财务接口 | 三大报表和财务摘要 | 当前核心适配未形成完整等价覆盖 | 保留报告期、公告时间、更正版本和 available_at；字段缺失不补零 |
| 股本 | get_gb_info / get_gb_info_by_date | 部分股本/股东接口候选 | 暂无已确认等价历史股本适配 | 保留来源差异，历史股本按可验证能力建设 |
| 市场/个股/板块统计 | GP/BK/SC 原生统计接口 | 可从快照或公开统计接口构建部分不同口径指标 | 可由历史行情派生部分指标 | TQ 原始 Value 数组先留存；其他来源只接入语义可比的独立指标，不能伪造 GP/BK/SC 对应关系 |

## 3. 当前代码落点

### 已有三源共同适配基础

- 股票日线：`collection/daily_bars.py`
- 指数日线：`collection/index_daily.py`
- 交易日历：`collection/calendar.py`
- 统一请求和采集注册：`collection/protocol.py`、`collection/engine.py`

### 已有来源差异化适配

- 公司行为：`collection/corporate_actions.py`
- 证券主数据：`collection/security_master.py`
- 指数历史成分：`collection/index_constituents.py`
- 行业/概念：`collection/industry.py`、`collection/industry_members.py`、`collection/concepts.py`
- 股本：`collection/share_capital.py`
- TQCenter 统计：`collection/market_statistics.py`

## 4. 本轮开发：统计适配器防静默缺失

TQCenter GP/BK/SC 统计接口是通达信原生能力，不应要求 AKShare/BaoStock 返回同名字段。当前实现保留原始 Value 数组，不解释其内部指标语义。

本轮补强：

- 请求字段必须在每个返回分组中明确出现；缺失字段和意外字段均报错，不静默形成部分数据。
- 允许明确返回空序列，表示该字段在请求区间没有观测；由覆盖率质量检查判断，而不是把空序列误判为字段缺失。
- 增加可选 `max_rows` 上限，避免异常响应无限扩张。
- 拒绝把单个字符串误当成字段序列。
- 这些属于离线契约逻辑；通过注入 callable 的单元测试不代表 TQCenter Windows 客户端已经连接成功。

## 5. 三源同步推进的下一批任务

### P0：共享数据域

1. 逐一对齐三源股票日线的日期、价格、成交量、成交额、停牌缺失和证券代码语义。
2. 逐一对齐三源指数日线，确认指数代码映射及不同指数历史起始日期。
3. 交易日历按来源能力保留 open/closed/unknown 三态；对 TQCenter SH-only 限制，不推断 SZ/BJ。
4. 证券主数据统一沪深北证券类型、上市日期和退市字段；当前状态和历史事件分离。

### P1：来源不同但业务相近的数据域

1. 公司行为三源保留原始计划/实施/除权字段，建设跨源事件匹配键，而不是直接覆盖。
2. 指数成分分别接入 TQCenter、BaoStock 历史能力和 AKShare 当前快照，按来源覆盖范围验收。
3. 行业/概念分别保留 taxonomy，增加跨来源映射表，不混淆分类体系。
4. 财务和股本按来源可用字段建设能力矩阵；缺失来源明确标记 unsupported/unknown。

### P2：统计与研究增强数据

1. TQCenter GP/BK/SC 统计保持原始接口适配。
2. AKShare/BaoStock 分别建设有明确语义的市场广度、成交统计等数据集。
3. 只有指标定义、单位、日期和统计口径一致时才进行跨源对账。
4. 对无法对齐的统计指标分别存储，不制造统一字段名。

## 6. 测试与验收边界

| 测试类型 | 当前可做 | 不能证明 |
|---|---|---|
| 纯函数/Schema/序列化单元测试 | 可做 | 不能证明供应商在线接口可用 |
| 注入 callable 的适配器契约测试 | 可做 | 不能证明本地 TQCenter 客户端、授权和数据下载范围正常 |
| AKShare/BaoStock 有界真实 Smoke | 在可用网络和服务条件下执行 | 不能证明全市场、全历史完整 |
| TQCenter Windows 真实 Smoke | 需 Windows 本地客户端和授权环境 | GitHub Actions/Linux CI 不可替代 |
| 历史覆盖与 PIT 业务验收 | 需要本地采集数据和证据包 | 单元测试通过不能替代 |

当前不因 TQCenter 不可在 Actions 中运行而暂停三源代码推进；但不触发虚假的 TQCenter live test，也不把离线测试结果写成真实数据通过。
