# 基于 Jev 决策模型的购物问答机器人

一个「先判断、再分类、后分派」的购物客服 Demo：

- **Jev 决策模型**（阿里云千问AI平台 System One）一次请求判断两件事：
  1. 用户问题是否与购物相关；
  2. 购物问题属于售前 / 售后 / 物流 / 退换货中的哪一类。
- 非购物问题固定回答「不知道」。
- 购物问题按类型路由到 **4 个独立 Agent**，由 Qwen 聊天模型生成回复。
- **LangGraph** 负责分类节点与条件路由，**Streamlit** 提供单页聊天界面。

## 一、整体架构

```mermaid
flowchart LR
    subgraph UI["Streamlit 单页 (app.py)"]
        CHAT["聊天界面<br/>分类详情 / 清空会话"]
    end

    subgraph BE["后端 (进程内)"]
        SVC["ChatService.chat()"]
        subgraph G["LangGraph 状态图"]
            C["classify<br/>Jev 决策模型"]
            U["unknown<br/>回答「不知道」"]
            P["presales_agent"]
            A["aftersales_agent"]
            L["logistics_agent"]
            R["returns_agent"]
            F["finalize"]
        end
        MEM[("InMemorySaver<br/>thread_id = session_id")]
    end

    JEV["Jev systemone<br/>POST /compatible-mode/v1/systemone"]
    QWEN["Qwen Chat Completions<br/>OpenAI 兼容接口"]

    CHAT -->|"进程内调用"| SVC --> C
    C -->|"P(购物) < 0.5"| U
    C -->|"售前"| P
    C -->|"售后"| A
    C -->|"物流"| L
    C -->|"退换货"| R
    P --> QWEN
    A --> QWEN
    L --> QWEN
    R --> QWEN
    U --> F
    P --> F
    A --> F
    L --> F
    R --> F
    F --> SVC
    G -.-> MEM
    C <--> JEV
```

一次 Jev 请求同时问两个问题（`noul` + `choice`），利用决策模型「一次前向、并行返回」的特性，不额外增加往返：

```json
{
  "model": "decision-model",
  "state": { "recent_dialogue": "...", "latest_question": "我的快递到哪了？" },
  "questions": {
    "is_shopping": { "type": "noul", "instructions": "..." },
    "category": {
      "type": "choice",
      "instructions": "...",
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

## 二、需求对照

| 作业要求 | 实现位置 |
| --- | --- |
| 非购物提问回答「不知道」 | `backend/graph.py` 的 `unknown` 节点；阈值判断在 `backend/jev.py` |
| 判断是否为售前 / 售后 / 物流 / 退换货 | `backend/jev.py` 的 `category` choice 问题（四选一） |
| 为每种类型单独定义 Agent | `backend/agents.py` + `backend/prompts.py`：四个 Agent 各有独立 system prompt |
| 基于 Jev（阿里云云端） | `backend/jev.py` 调用 `maas.qianwenaiapi.com/compatible-mode/v1/systemone` |
| 多轮对话 | LangGraph `InMemorySaver`，`thread_id = Streamlit session_id` |

## 三、文件结构

```
week17/作业一/
├── app.py                     # Streamlit 入口
├── backend/
│   ├── config.py              # 环境变量与默认值
│   ├── schemas.py             # 数据契约与固定文案
│   ├── jev.py                 # Jev systemone 客户端（httpx + 重试）
│   ├── prompts.py             # 四个 Agent 的 system prompt
│   ├── agents.py              # Agent 定义 + Qwen 调用
│   ├── graph.py               # LangGraph 状态图、路由、依赖注入
│   └── service.py             # 对外 chat() 接口
├── tests/test_routing.py      # 离线路由测试（假 Jev / 假 LLM）
├── scripts/smoke_test.py      # 真实 API 冒烟脚本
├── docs/superpowers/specs/    # 设计文档
├── .env.example
├── requirements.txt
└── README.md
```

## 四、快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置 API Key

```bash
cp .env .env
```

在 `.env` 中填入千问AI平台的 Key：

```bash
DASHSCOPE_API_KEY=sk-你的Key
```

Jev 与 Qwen 默认都走 `https://maas.qianwenaiapi.com/compatible-mode/v1`；如果实际账号只能访问 DashScope，把 `JEV_BASE_URL` / `QWEN_BASE_URL` 改成对应地址即可。

### 3. 启动

```bash
streamlit run app.py
```

浏览器打开后即可聊天；每条助手回复下方的「分类详情」会显示是否购物、概率、分类、置信度和 Jev 耗时。

### 4. 离线测试（无需 Key）

```bash
python -m unittest discover -s tests -v
```

### 5. 真实 API 冒烟

```bash
python scripts/smoke_test.py
```

## 五、配置项

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DASHSCOPE_API_KEY` | 无 | 必填，Jev 与 Qwen 共用 |
| `JEV_BASE_URL` | `https://maas.qianwenaiapi.com/compatible-mode/v1` | 决策模型接口前缀 |
| `JEV_MODEL` | `decision-model` | 决策模型名（preview 于 2026-12-14 下线，不用） |
| `JEV_SHOPPING_THRESHOLD` | `0.5` | 购物相关概率阈值，`>=` 才进入分类 |
| `JEV_TIMEOUT_SECONDS` | `20` | Jev 超时 |
| `JEV_MAX_RETRIES` | `2` | Jev 首次调用之外的重试次数 |
| `QWEN_BASE_URL` | `https://maas.qianwenaiapi.com/compatible-mode/v1` | 聊天模型接口前缀 |
| `QWEN_MODEL` | `qwen-plus` | 聊天模型名 |
| `QWEN_TIMEOUT_SECONDS` | `60` | Qwen 超时 |
| `QWEN_MAX_RETRIES` | `1` | Qwen 首次调用之外的重试次数 |
| `QWEN_TEMPERATURE` | `0.7` | 回复温度 |
| `MAX_HISTORY_MESSAGES` | `12` | 送入 Jev / Agent 的最大历史消息条数 |

## 六、演示用例

| 输入 | 期望结果 |
| --- | --- |
| 今天天气怎么样？ | 回答「不知道」，不调用任何 Agent |
| 这款耳机支持降噪吗？ | 售前 Agent |
| 买了两天就坏了怎么办？ | 售后 Agent |
| 我的快递到哪了？ | 物流 Agent |
| 怎么退货，运费谁出？ | 退换货 Agent |
| （先问退货）那退款要几天？ | 仍为退换货 Agent，能接上下文 |

## 七、关键设计说明

- **Jev 失败不等于非购物**：Jev 超时或响应异常时返回「服务暂时不可用」，不会误回「不知道」。
- **置信度只展示、不参与路由**：只要判定为购物相关，就按 Jev 选出的类型交给对应 Agent；分类置信度显示在界面上。
- **分类结果校验**：`choice` 必须是四个类别之一，否则按服务异常处理，不做猜测性路由。
- **Agent 不编造业务数据**：没有商品库、订单系统和物流接口，提示词明确要求不编造价格、库存、单号、物流状态。
- **记忆仅进程内**：`InMemorySaver` 适合作业演示；应用重启后会话历史丢失。

## 八、参考

- 决策模型 API 文档：<https://platform.qianwenai.com/docs/api-reference/decision-model-api>
- 设计文档：[`docs/superpowers/specs/2026-12-10-shopping-chatbot-design.md`](docs/superpowers/specs/2026-12-10-shopping-chatbot-design.md)
