# 基于 Jev 决策模型的购物问答机器人 — 设计文档

- 日期：2026-12-10
- 作业：week17 作业一
- 状态：已与用户确认

## 1. 背景与目标

构建一个购物问答对话机器人：

1. 用户输入问题，先判断是否与购物相关；不相关时回答「不知道」。
2. 购物相关的问题再分类为：售前、售后、物流、退换货。
3. 每个类型由一个独立 Agent 负责回复。

技术选型已确认：

- **Jev 决策模型**（阿里云千问AI平台 System One）负责「是否购物相关」和「问题类型」两项判断。
- **LangGraph** 负责编排分类与路由。
- **Qwen 聊天模型**（OpenAI 兼容接口）负责各 Agent 的回复生成。
- **Streamlit 单页聊天界面**作为交付形态。

## 2. 范围与非目标

### 在范围内

- 单会话多轮对话，会话内共享上下文。
- 非购物问题固定回复「不知道」。
- 四类购物问题的分类与分流回复。
- 分类结果（概率、置信度）在界面上可见，便于演示。
- 离线单元测试（不依赖真实 API Key）。
- 真实 API 的冒烟测试脚本。

### 非目标

- 不接商品库、订单系统、物流接口或售后政策数据库。
- 不做用户登录、会话持久化到数据库、并发压测。
- 不做流式输出。
- 不做意图的少量样本微调。
- 不实现虚构的「转人工」「工单」等业务系统。

## 3. 术语

| 术语 | 含义 |
| --- | --- |
| Jev / 决策模型 | 千问AI平台的 `decision-model`，输入状态 + 问题，输出结构化决策（choice / noul / score），不生成文本 |
| noul | 是非判断，返回「是」的概率，取值 0～1 |
| choice | 多选一分类，返回选中项、置信度和各项概率 |
| 售前 | 商品功能、规格、价格、优惠、库存、购买建议 |
| 售后 | 已购商品的质量、使用、维修、投诉 |
| 物流 | 发货、配送时效、快递单号、签收异常 |
| 退换货 | 退货、换货、退款、七天无理由、运费 |

## 4. 整体架构

```
┌──────────────────────────────┐
│ Streamlit 单页聊天 (app.py)   │
│ 聊天记录 / 分类详情 / 清空会话 │
└──────────────┬───────────────┘
               │ service.chat(session_id, text)
               ▼
┌──────────────────────────────┐
│ LangGraph 状态图 (graph.py)   │
│                              │
│ START → classify             │
│           │                  │
│           ├─ 非购物 ─→ unknown ─────────────┐
│           ├─ 售前 ───→ presales_agent       │
│           ├─ 售后 ───→ aftersales_agent     │
│           ├─ 物流 ───→ logistics_agent      │
│           └─ 退换货 ─→ returns_agent        │
│                              │              │
│                         finalize ←──────────┘
│                              ▼               │
│                             END              │
└───────┬──────────────────────┬───────────────┘
        │                      │
        ▼                      ▼
 Jev systemone 接口      Qwen Chat Completions
 (千问AI平台)            (千问AI平台 OpenAI 兼容)
```

关键点：

- 单进程运行：Streamlit 直接 import 后端模块，不额外启动 FastAPI。
- Jev 与 Qwen 使用同一个 API Key（`DASHSCOPE_API_KEY`）和同一个 base URL。
- 会话记忆由 LangGraph checkpointer 维护，`thread_id = session_id`。

## 5. Jev 分类层

### 5.1 接口

- 方法：`POST`
- 地址：`{JEV_BASE_URL}/systemone`
- 默认 `JEV_BASE_URL = https://maas.qianwenaiapi.com/compatible-mode/v1`
- 认证：`Authorization: Bearer <DASHSCOPE_API_KEY>`
- 模型：`decision-model`（正式版；`decision-model-preview` 于 2026-12-14 下线，不使用）

### 5.2 请求体

一次请求同时问两个问题，利用决策模型一次前向并行返回的特性：

```json
{
  "model": "decision-model",
  "state": {
    "recent_dialogue": "用户：这款耳机多少钱？\n助手：……",
    "latest_question": "那它支持降噪吗？"
  },
  "questions": {
    "is_shopping": {
      "type": "noul",
      "instructions": "用户最新问题是否与购物相关？购物相关包括商品咨询、价格、购买、订单、物流、售后、退换货等；闲聊、常识、新闻、天气、编程等一律不算。"
    },
    "category": {
      "type": "choice",
      "instructions": "若问题与购物相关，将其分到唯一类型；判断时优先看用户最新问题，必要时结合最近对话。",
      "criteria": {
        "presales": "售前：商品功能、规格、价格、优惠、库存、购买建议",
        "aftersales": "售后：已购商品的质量、使用、维修、投诉",
        "logistics": "物流：发货、配送时效、快递单号、签收异常",
        "returns": "退换货：退货、换货、退款、七天无理由、运费"
      }
    }
  }
}
```

`state` 使用对象形式，便于后续扩展；`recent_dialogue` 最多带最近 `MAX_HISTORY_MESSAGES` 条消息。

### 5.3 响应读取

响应示例（节选）：

```json
{
  "answers": {
    "is_shopping": { "type": "noul", "noul": 0.97 },
    "category": {
      "type": "choice",
      "choice": "presales",
      "confidence": 0.93,
      "probabilities": { "presales": 0.93, "aftersales": 0.01, "logistics": 0.02, "returns": 0.04 }
    }
  },
  "usage": { "input_tokens": 210 },
  "latency_ms": 48.2
}
```

读取规则：

- `shopping_probability = answers.is_shopping.noul`
- `category = answers.category.choice`
- `category_confidence = answers.category.confidence`
- `category_probabilities = answers.category.probabilities`

### 5.4 判定规则

- `shopping_probability >= JEV_SHOPPING_THRESHOLD`（默认 0.5）：视为购物相关，按 `category` 路由。
- `shopping_probability < JEV_SHOPPING_THRESHOLD`：走非购物分支，回复「不知道」。
- `category` 必须是四个键之一；否则视为分类异常（见 7.3），不做猜测性路由。
- `category_confidence` 只在界面展示，不参与路由：只要判定为购物相关，就按 Jev 选出的类型交给对应 Agent。

阈值可从 `.env` 覆盖，方便演示误判边界。

## 6. Agent 层

### 6.1 共同设定

- 模型：`QWEN_MODEL`，默认 `qwen-plus`，通过 `langchain_openai.ChatOpenAI` 调用。
- 地址：`{QWEN_BASE_URL}`，默认 `https://maas.qianwenaiapi.com/compatible-mode/v1`。
- 温度：0.7。
- 输入：Agent 的 system prompt + 最近 `MAX_HISTORY_MESSAGES` 条对话 + 当前用户消息。
- 所有 Agent 共同遵守：
  - 只回答自己类型内的问题，不越界。
  - 不编造订单号、物流状态、库存、具体价格等无法核实的信息；信息不足时向用户追问。
  - 不使用 Markdown 表格；回复控制在 2～5 句话，必要时用短列表。

### 6.2 四个 Agent 的职责

| Agent | system prompt 要点 | 典型问题 |
| --- | --- | --- |
| 售前 Agent (`presales_agent`) | 热情、专业；介绍功能/规格/价格/优惠，给出购买建议；具体商品信息不足时请用户提供商品名称或型号 | 「这款耳机支持降噪吗？」「双十一有什么优惠？」 |
| 售后 Agent (`aftersales_agent`) | 先共情，再给排查或处理步骤；说明可走保修/售后检测；不承诺无法兑现的赔偿 | 「买了两天就坏了怎么办？」「这个按键失灵了」 |
| 物流 Agent (`logistics_agent`) | 简洁；说明发货/配送时效、如何查单号、签收异常如何处理；引导用户提供订单号 | 「我的快递到哪了？」「怎么还没发货？」 |
| 退换货 Agent (`returns_agent`) | 讲清退货/换货/退款流程、条件、运费归属和所需材料；区分退款与退货 | 「怎么退货，运费谁出？」「退款要几天？」 |

### 6.3 多轮上下文

- 同一 Streamlit 会话共用一个 `session_id`，LangGraph 用 `InMemorySaver` 按 `thread_id` 保存消息。
- 分类节点读取最近对话 + 当前消息，因此「那退款要几天？」能继承上一轮「怎么退货」的语境。
- 路由到的 Agent 读取同一段历史，不区分「哪个 Agent 服务过」。
- 点击「清空会话」：生成新的 `session_id` 并清空界面消息，旧会话记忆不再使用。

## 7. 非购物与异常处理

### 7.1 非购物

- 回复固定为：`不知道`
- 不追加解释、不推荐其他服务。
- 界面的分类详情仍展示 `is_shopping` 概率和耗时。

### 7.2 Jev 调用失败

- 超时默认 20 秒；失败后重试 2 次（指数退避 0.5s、1s）。
- 最终失败（网络错误、非 2xx、响应结构缺失）：回复「抱歉，服务暂时不可用，请稍后再试。」
- **不得**把 Jev 失败当成非购物而回复「不知道」。
- 失败信息记入 Streamlit 的 `st.error`，分类详情标记为「分类失败」。

### 7.3 分类结果异常

- `answers` 缺少 `is_shopping` 或 `category`，或 `category` 不在四类中：按服务异常处理，回复统一错误文案，不猜测路由。

### 7.4 Qwen 调用失败

- 超时默认 60 秒，失败后重试 1 次。
- 最终失败：回复「抱歉，回复生成失败，请稍后再试。」并在界面显示错误。
- 用户消息仍保留在会话历史中。

### 7.5 配置缺失

- 启动时读取 `DASHSCOPE_API_KEY`；为空时页面直接显示配置提示，禁止发送消息。

## 8. 文件结构

```
week17/作业一/
├── app.py                     # Streamlit 入口
├── backend/
│   ├── __init__.py
│   ├── config.py              # 环境变量与默认值
│   ├── schemas.py             # Classification / ChatResult 数据契约
│   ├── jev.py                 # Jev systemone 客户端（httpx）
│   ├── prompts.py             # 四个 Agent 的 system prompt
│   ├── agents.py              # Agent 提示词映射 + Qwen 调用
│   ├── graph.py               # LangGraph 状态图、路由、依赖注入
│   └── service.py             # 对外 chat() 接口
├── tests/
│   └── test_routing.py        # 假 Jev / 假 LLM 的离线路由测试
├── scripts/
│   └── smoke_test.py          # 真实 API 冒烟脚本
├── docs/superpowers/specs/    # 本文档
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

## 9. 配置项

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DASHSCOPE_API_KEY` | 无 | 必填，Jev 与 Qwen 共用 |
| `JEV_BASE_URL` | `https://maas.qianwenaiapi.com/compatible-mode/v1` | 决策模型接口前缀 |
| `JEV_MODEL` | `decision-model` | 决策模型名 |
| `JEV_SHOPPING_THRESHOLD` | `0.5` | 购物相关概率阈值 |
| `JEV_TIMEOUT_SECONDS` | `20` | Jev 超时 |
| `JEV_MAX_RETRIES` | `2` | Jev 重试次数 |
| `QWEN_BASE_URL` | `https://maas.qianwenaiapi.com/compatible-mode/v1` | 聊天模型接口前缀 |
| `QWEN_MODEL` | `qwen-plus` | 聊天模型名 |
| `QWEN_TIMEOUT_SECONDS` | `60` | Qwen 超时 |
| `QWEN_MAX_RETRIES` | `1` | Qwen 失败后的重试次数（首次调用之外） |
| `MAX_HISTORY_MESSAGES` | `12` | 送入 Jev / Agent 的最大历史消息条数 |

`JEV_MAX_RETRIES` 与 `QWEN_MAX_RETRIES` 都表示首次调用之外的重试次数；`JEV_MAX_RETRIES=2` 即最多请求 3 次。

## 10. 界面要求

- 页面标题与简短说明。
- 聊天区域使用 `st.chat_message`，用户与助手消息区分显示。
- 助手消息下方提供「分类详情」折叠区：
  - 是否购物相关及概率
  - 分类结果及置信度
  - 各类别概率
  - Jev 耗时
- 侧边栏显示当前模型、阈值，提供「清空会话」按钮。
- 非购物、服务异常、分类失败在详情区有明确标记。

## 11. 测试与验收

### 11.1 离线单元测试

`tests/test_routing.py` 通过依赖注入使用假 Jev 客户端和假 Agent 执行器，不访问网络：

1. 非购物问题 → 回复「不知道」，不调用任何 Agent。
2. 概率恰好等于阈值 → 视为购物相关。
3. 四类问题分别路由到对应 Agent。
4. Jev 抛异常 → 回复服务异常文案，不回复「不知道」。
5. 分类键非法 → 服务异常文案。
6. 多轮：第二轮分类输入中包含第一轮对话。

### 11.2 真实 API 冒烟

`scripts/smoke_test.py` 依次输入下列问题并打印分类结果与回复：

| 输入 | 期望 |
| --- | --- |
| 今天天气怎么样 | 不知道 |
| 这款耳机支持降噪吗 | 售前 |
| 买了两天就坏了怎么办 | 售后 |
| 我的快递到哪了 | 物流 |
| 怎么退货，运费谁出 | 退换货 |
| （先问退货）那退款要几天 | 退换货，且能接上下文 |

### 11.3 完成标准

- 离线测试全部通过。
- 有 Key 时冒烟脚本五类结果符合预期。
- README 能按步骤启动 Streamlit 并复现演示。

## 12. 风险与说明

- **Jev 可用性**：代码默认千问AI平台接口；若实际 Key 只能访问 DashScope，改 `JEV_BASE_URL` 即可，不影响其他逻辑。
- **模型名变化**：`qwen-plus`、`decision-model` 均通过环境变量覆盖。
- **记忆不持久**：`InMemorySaver` 只在进程内有效，刷新应用且线程被销毁后丢失；本作业接受。
- **Prompt-only 回复**：没有真实业务数据，Agent 的回答属于演示性质，提示词已约束不编造具体状态。
- **preview 下线**：只使用 `decision-model`，避免 2026-12-14 后 preview 不可用。
