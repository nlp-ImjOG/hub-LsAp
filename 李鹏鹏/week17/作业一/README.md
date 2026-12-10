# 购物场景对话机器人（Jev 决策模型 + 分场景 Agent）

基于阿里云千问AI平台（百炼）构建的电商客服对话机器人：用 **Jev 决策模型**（System One）判断提问是否与购物相关、属于哪类场景，再把问题分派给该场景专属的 **Agent** 生成回复。

- 决策（分类、路由）：`POST /compatible-mode/v1/systemone`，一次前向返回结构化判定，不生成文本
- 回复（自然语言）：`POST /compatible-mode/v1/chat/completions`，由各场景 Agent 自己的 system prompt 驱动

---

## 一、需求与实现对应

| 作业要求 | 实现方式 | 代码位置 |
| --- | --- | --- |
| 用户可以输入购物相关提问；不是购物相关的回答"不知道" | Jev 的 `noul` 问题 `is_shopping` 返回 P(购物相关)，低于阈值直接回复 `不知道`，不调用任何 Agent | `bot.py: QUESTIONS / route / ask` |
| 购物提问需判断为 售前 / 售后 / 物流 / 退换货 类型 | Jev 的 `choice` 问题 `category`，四类选项 + `other` 兜底 | `bot.py: QUESTIONS["category"]` |
| 每类单独定义 Agent 回复 | 四个独立 system prompt 的 Agent，按类别分派 | `agents.py: PROMPTS / answer` |
| 环境 Python 3.12 | 类型标注用 `X | None`、`list[dict]` 等 3.10+ 语法 | 全部 |

---

## 二、整体架构

```
用户提问（多轮）
      │
      ▼
┌──────────────────────────────────────────────┐
│ JevClient.decide(state, questions)           │  一次 HTTP 请求 / 一次前向
│   state     = {question, previous_question}  │
│   questions = is_shopping(noul) + category(choice) │
└──────────────────────────────────────────────┘
      │ answers
      ├─ is_shopping.noul < SHOPPING_THRESHOLD ──► 回复「不知道」（不消耗生成模型）
      │
      └─ category.choice ∈ {presale, aftersale, logistics, returns, other}
                    │
                    ▼
┌──────────────────────────────────────────────┐
│ agents.answer(category, question, history)   │  OpenAI 兼容 chat/completions
│   system = PROMPTS[category] + 店铺政策        │
│   history = 最近 6 条消息                      │
└──────────────────────────────────────────────┘
                    │
                    ▼
            该场景 Agent 的回复
```

**为什么把"是否购物相关"和"分类"放进同一次 Jev 请求**：System One 支持一次请求携带多个类型化问题并行评估，两个判定共用同一份 `state`，因此路由只花一次往返（几十毫秒），输出是直接可用的 JSON，不需要让对话模型"顺手判一下"再解析自然语言。

---

## 三、目录结构

```
作业一/
├── api.py         云端调用层：JevClient（决策模型）+ chat（千问对话生成）+ 重试
├── agents.py      四个场景 Agent 的提示词、共享店铺政策、调用入口
├── bot.py         路由流水线 ShoppingBot + 命令行对话界面
├── test_bot.py    离线自检：10 项断言，不连网、不花钱
├── requirements.txt
└── README.md
```

| 文件 | 关键符号 | 作用 |
| --- | --- | --- |
| `api.py` | `post_json()` | 统一 POST，429/5xx 退避重试两次 |
| `api.py` | `JevClient.decide()` | 调用 `/systemone`，返回 `answers` 字典 |
| `api.py` | `chat()` | 调用对话模型，返回字符串 |
| `agents.py` | `PROMPTS` / `LABELS` / `answer()` | 四个 Agent 的提示词与分派执行 |
| `bot.py` | `QUESTIONS` / `ShoppingBot.route()` / `ShoppingBot.ask()` | 判定、分类、兜底、多轮历史 |
| `bot.py` | `main()` | 命令行循环 |

---

## 四、核心实现细节

### 4.1 路由判定（`bot.py`）

两个问题一次发出：

```python
QUESTIONS = {
    "is_shopping": {
        "type": "noul",                       # 是非判断，返回 P(yes) ∈ [0,1]
        "instructions": "用户的这句话是否在咨询或反馈网购购物相关的问题（商品、下单、支付、配送、售后、退换货等）？",
        "criteria": {
            "true":  "在问购物相关的事，包括商品咨询、订单、支付、配送、质量、退换货",
            "false": "与购物无关，如闲聊、天气、编程、新闻、学习、常识问答",
        },
    },
    "category": {
        "type": "choice",                     # 多选一，返回 choice + confidence + probabilities
        "instructions": "若这句话与购物相关，它属于哪一类？先看用户诉求落在哪个环节。",
        "criteria": {
            "presale":   "购买前咨询：商品参数、尺码、材质、库存、价格、优惠、推荐与对比",
            "aftersale": "下单后商品本身的问题：质量瑕疵、破损、少发错发、功能故障、使用方法、发票、保修、投诉",
            "logistics": "配送环节：什么时候发货、快递进度、物流停滞、修改地址、运费、签收异常",
            "returns":   "退货、换货、退款、价保、取消订单、7 天无理由",
            "other":     "与购物相关，但不属于以上四类，或无法判断具体环节",
        },
    },
}
```

实际发出的请求与返回（示意值）：

```json
// POST /compatible-mode/v1/systemone
{
  "model": "decision-model",
  "state": {"question": "我的快递三天没动了", "previous_question": "订单 12345"},
  "questions": { "is_shopping": {...}, "category": {...} }
}

// 响应
{
  "answers": {
    "is_shopping": {"type": "noul", "noul": 0.997},
    "category":    {"type": "choice", "choice": "logistics", "confidence": 0.94,
                    "probabilities": {"logistics": 0.96, "aftersale": 0.03, "other": 0.01}}
  },
  "usage": {"input_tokens": 320},
  "latency_ms": 58.3
}
```

判定逻辑（`ShoppingBot.route`）：

```python
answers = self.jev.decide(self._state(question), QUESTIONS)
if answers["is_shopping"].get("noul", 0.0) < self.threshold:   # 默认 0.5
    return None                                                # → 回复「不知道」
category = answers["category"].get("choice")
return category if category in agents.PROMPTS else FALLBACK_CATEGORY   # other/异常 → aftersale
```

### 4.2 四个 Agent（`agents.py`）

四个 Agent 共享同一段店铺政策（`POLICY`），但职责边界、处理步骤、禁止事项各不相同：

| 类别 | 键 | 职责 | 关键约束 |
| --- | --- | --- | --- |
| 售前 | `presale` | 参数、尺码、材质、库存价格、优惠、对比与选购建议 | 不编造价格库存参数；模糊需求先反问用途预算 |
| 售后 | `aftersale` | 质量瑕疵、破损、少发错发、故障、安装、发票保修 | 先共情并要订单号；给自查步骤；不承诺政策外补偿 |
| 物流 | `logistics` | 发货时间、快递进度、停滞、改地址、运费、签收异常 | 无运单数据不编造轨迹；给催件/拦截/理赔路径 |
| 退换货 | `returns` | 退货、换货、退款、价保、取消订单 | 先判政策（7 天无理由/二次销售/特殊商品）再给步骤 |

全部提示词把回复长度限制在 5 行以内，并要求先给结论，保证客服口吻、可直接上线。

### 4.3 多轮对话

- `ShoppingBot.history` 记录 `{role, content}`，回复时带最近 6 条给 Agent，保证同一会话内连贯。
- 判定时把**上一轮用户提问**一并放进 `state.previous_question`，让"那退货要钱吗"这类省略主语的追问也能正确分类。

---

## 五、环境准备（Python 3.12）

```bash
python --version          # 需要 3.12
pip install -r requirements.txt
```

`requirements.txt`：

```
requests>=2.31
openai>=1.40
python-dotenv>=1.0
```

配置 API Key（在千问AI平台 / 百炼控制台创建）：

```bash
# Linux / macOS
export DASHSCOPE_API_KEY=sk-xxx

# Windows PowerShell
$env:DASHSCOPE_API_KEY="sk-xxx"
```

或写入项目根目录 `.env`（`api.py` 导入时用 python-dotenv 自动加载）：

```
DASHSCOPE_API_KEY=sk-xxx
```

### 环境变量一览

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DASHSCOPE_API_KEY` | — | **必填**，千问AI平台 API Key |
| `QWEN_BASE_URL` | `https://maas.qianwenaiapi.com/compatible-mode/v1` | 百炼账号改成 `https://dashscope.aliyuncs.com/compatible-mode/v1` 或业务空间地址 `https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1` |
| `DECISION_MODEL` | `decision-model` | 决策模型；`decision-model-preview` 于 2026-12-14 下线，不要用 |
| `CHAT_MODEL` | `qwen3.8-flash` | 各 Agent 的生成模型；百炼上可用 `qwen-flash` / `qwen-plus` |
| `SHOPPING_THRESHOLD` | `0.5` | P(购物相关) 阈值；调高更保守（更容易答"不知道"） |

---

## 六、运行与验证

```bash
python test_bot.py     # 离线自检：10 项断言，不调接口、不花钱
python bot.py          # 启动对话，输入 q / quit / exit 退出
```

`test_bot.py` 覆盖的逻辑（用假 Jev 和假 Agent 顶替网络调用）：

1. 非购物提问 → 返回 `不知道`，且**不触发**任何 Agent；
2. 四个类别分别路由到自己的 Agent；
3. `other` 与未知类别 → 兜底到售后 Agent；
4. `noul == threshold` 时按购物相关处理（边界）；
5. 多轮：`history` 累积，追问时把上一轮问题带进 `state`。

预期输出：

```
全部 10 项断言通过
```

### 示例会话（回复内容为示意）

```
你：这件羽绒服有 160 的码吗
[路由] 售前 Agent
机器人：<售前 Agent 依据店铺政策回答尺码/库存，缺资料时反问具体款式>

你：耳机用了一周左耳没声音了
[路由] 售后 Agent
机器人：<先共情 + 要订单号 + 给排查步骤>

你：我的快递三天没动了
[路由] 物流 Agent
机器人：<要运单号 + 说明催件时效>

你：买错了想退，运费谁出
[路由] 退换货 Agent
机器人：<判断是否符合 7 天无理由 + 说明运费承担方>

你：帮我写个快速排序
[路由] 非购物相关，直接兜底
机器人：不知道
```

---

## 七、设计取舍

- **路由用 Jev 而不是提示对话模型输出 JSON**：判定标准写在 `criteria` 里结构化传入，不依赖 prompt 措辞；返回 `choice` + `probabilities` + `confidence`，没有 code fence 和多余文字，无需容错解析；不产生输出 token，成本和延迟与提示词长度基本无关。
- **`other` 兜底到售后**：购物相关但落不进四类（如投诉、组合问题）时不直接回"不知道"，避免丢单。
- **阈值可调**：`confidence` / `noul` 低说明模型拿不准，生产环境可把这类请求转人工；作业里统一用固定回复"不知道"。
- **回复与判定分离**：Jev 只做判断不生成文本，自然语言回复交给千问；两者用同一个 `base_url` 和同一个 Key，配置成本低。
- **失败处理**：`post_json` 对 429/500/503/529 退避重试两次，非 200 直接抛出带响应体前 500 字符的异常，便于定位 Key、模型名或参数问题。

---

## 八、常见问题排查

| 现象 | 排查方向 |
| --- | --- |
| `RuntimeError: 未设置环境变量 DASHSCOPE_API_KEY` | Key 未配置，或 `.env` 不在运行目录 |
| HTTP 401 | Key 无效 / 与 base_url 不匹配（千问AI平台与百炼的 Key 不通用） |
| HTTP 422 或 400 `InvalidParameter` | 请求体字段问题，看响应里的 `details.field` |
| HTTP 429 / 529 | 触发限流，`post_json` 已自动退避重试，仍失败则降低调用频率 |
| 模型不存在 | `CHAT_MODEL` / `DECISION_MODEL` 与当前平台可用模型不一致 |
| 购物问题被判成"不知道" | 调低 `SHOPPING_THRESHOLD`，或在 `is_shopping.criteria` 里补充"算购物相关"的边界描述 |
| 分类总落到 `other` | 在 `category.criteria` 中补充该类别的典型说法 |

---

## 九、可扩展方向

- 阈值分流：`confidence` 低时转人工坐席，而非直接回复；
- 结构化业务数据：把商品库/订单/运单查询作为工具接入各 Agent，消除"缺资料反问"；
- 低成本反问：用 Jev 的 `noul` 判断"信息是否足够回复"，不足时只发一条追问；
- 界面：`ShoppingBot` 与 UI 解耦，可直接套 Streamlit / FastAPI 暴露成 HTTP 服务。
