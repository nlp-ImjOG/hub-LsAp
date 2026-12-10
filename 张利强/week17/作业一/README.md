# 购物对话机器人

基于阿里云决策模型与 DeepSeek 的智能购物客服对话机器人，支持多轮对话、意图分类与分类路由回复。

## 项目简介

本项目实现一个购物相关的对话机器人，核心能力：

- **意图判断**：判断用户提问是否与购物相关，非购物问题返回固定话术
- **分类路由**：购物相关问题自动分类为售前 / 售后 / 物流 / 退换货四类
- **分类 Agent**：每类问题由独立的 Agent（基于通用话术 + `deepseek-v4.1-flash`）生成回复
- **置信度过滤**：分类置信度低于阈值时返回“请换个说法”
- **多轮对话**：维护会话历史，支持上下文追问

## 架构概览

```
用户输入
   │
   ▼
┌─────────────────────────────┐
│ 决策模型 decision-model-preview │  ← systemone 端点
│  · is_shopping (noul)        │
│  · category (choice 四分类)   │
└─────────────────────────────┘
   │
   ├─ 非购物相关 ──────────────► "不知道，我只能回答购物相关问题"
   │
   ├─ 分类置信度 < 0.7 ────────► "请换个说法"
   │
   ▼
┌─────────────────────────────┐
│ 分类路由                     │
│  售前 / 售后 / 物流 / 退换货   │
└─────────────────────────────┘
   │
   ▼
┌─────────────────────────────┐
│ deepseek-v4.1-flash          │  ← 百炼 OpenAI 兼容接口
│  · 独立 system prompt         │
│  · 携带多轮历史               │
└─────────────────────────────┘
   │
   ▼
回复用户
```

## 技术栈

| 组件 | 用途 | 端点 |
|---|---|---|
| `decision-model-preview` | 意图判断与四分类 | `https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1/systemone` |
| `deepseek-v4.1-flash` | 分类 Agent 回复生成 | `https://dashscope.aliyuncs.com/compatible-mode/v1` |
| Python 3.8+ | 运行环境 | — |
| `requests` / `openai` | HTTP 调用 | — |

## 环境准备

### 1. 安装依赖

```bash
pip install requests openai
```

### 2. 配置 API Key

两个模型均使用阿里云百炼（DashScope）API Key，通过环境变量注入：

```bash
export DASHSCOPE_API_KEY="your-api-key"
```

> 请确保该 Key 对 `decision-model-preview` 端点与 `deepseek-v4.1-flash` 模型均有调用权限。

## 快速开始

### 运行示例

```python
# main.py
from chatbot import ShoppingChatbot

bot = ShoppingChatbot()

# 多轮对话示例
print(bot.chat("这个耳机有货吗？"))          # 售前
print(bot.chat("那我昨天买的那个什么时候到？"))  # 物流（依赖上下文）
print(bot.chat("今天天气怎么样？"))            # 非购物 → 不知道
```

### 核心模块说明

#### `call_decision(user_input, history)`

调用决策模型，一次请求同时返回两个问题的结构化结果：

- `is_shopping.noul`：P(是购物相关) 的概率
- `category.choice` + `category.confidence`：四分类结果与置信度

请求中 `state` 字段携带历史对话，`questions` 字段定义 `noul` 与 `choice` 两类问题及分类标准。

#### `generate_reply(category, user_input, history)`

根据分类结果选择对应的 system prompt，调用 `deepseek-v4.1-flash` 生成回复。`messages` 数组按 `system → 历史 user/assistant → 当前 user` 顺序拼接，实现多轮上下文。

#### `handle(user_input, history)`

主流程控制：

1. 调用决策模型
2. `is_shopping` 概率 `< 0.5` → 返回“不知道，我只能回答购物相关问题”
3. `category.confidence < 0.7` 或分类缺失 → 返回“请换个说法”
4. 置信度达标 → 路由到对应 Agent 生成回复

## 阈值与判断规则

| 判断项 | 规则 | 说明 |
|---|---|---|
| 是否购物相关 | `is_shopping.noul < 0.5` → 非购物 | `noul` 返回 P(是) 的概率，用 0.5 作为分界 |
| 分类置信度 | `category.confidence < 0.7` → 请换个说法 | 分类不确定时拒绝回复，避免误导 |
| 分类缺失 | `category` 为空 → 请换个说法 | 兜底处理 |

> 阈值可在 `config.py` 中调整，建议上线后根据实际置信度分布观察效果。

## Agent 话术设计

四类 Agent 均基于通用话术，不查询实时数据，差异完全由 system prompt 控制。每个 prompt 明确职责边界，避免模型越界回复：

| Agent | 职责范围 | 明确排除 |
|---|---|---|
| 售前 | 商品咨询、推荐、库存、价格 | 售后、物流、退换货 |
| 售后 | 商品使用、质量、投诉 | 物流查询、退换货流程 |
| 物流 | 配送进度、快递查询、发货时间 | 商品推荐、退换货 |
| 退换货 | 退货、换货、退款流程与政策 | 售前推荐、物流查询 |

## 多轮对话说明

决策模型与 `deepseek-v4.1-flash` 均为无状态模型，会话状态由业务代码维护：

- **决策模型**：历史对话序列化后放入 `state` 字段，帮助分类模型理解指代与追问（如“那昨天买的那个呢”）
- **回复生成**：标准 `messages` 数组携带历史，保证回复连贯

建议对历史做长度控制（如保留最近 N 轮或做摘要），避免超长上下文影响分类与生成质量。

## 配置项

建议将以下参数集中到 `config.py`：

```python
DECISION_URL = "https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1/systemone"
DECISION_MODEL = "decision-model-preview"
DEEPSEEK_BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEEPSEEK_MODEL = "deepseek-v4.1-flash"
SHOPPING_THRESHOLD = 0.5      # is_shopping 分界
CATEGORY_THRESHOLD = 0.7      # 分类置信度阈值
MAX_HISTORY_TURNS = 10        # 历史保留轮数
```

## 错误处理建议

- **决策模型超时/失败**：返回兜底话术（如“服务繁忙，请稍后再试”），不阻塞用户
- **分类置信度异常值**：对 `confidence` 做范围校验，缺失时按“请换个说法”处理
- **`deepseek-v4.1-flash` 调用失败**：降级返回通用回复或提示重试
- **API Key 缺失**：启动时校验环境变量，快速失败

## 已知边界

- 决策模型端点域名 `maas.qianwenaiapi.com` 与公开文档标准格式不同，以实际可用端点为准；`deepseek-v4.1-flash` 走 `dashscope.aliyuncs.com`，两者分别配置
- `decision-model-preview` 为预览版模型，访问权限与稳定性需关注
- 通用话术 Agent 不具备订单/物流实时查询能力，涉及具体订单的追问需引导用户提供单号或转人工

## 目录结构建议

```
作业一/
├── README.md
├── config.py          # 端点、模型名、阈值配置
├── chatbot.py         # ShoppingChatbot 类：handle / call_decision / generate_reply
├── prompts.py         # 四类 Agent 的 system prompt
└── main.py            # 运行示例
```