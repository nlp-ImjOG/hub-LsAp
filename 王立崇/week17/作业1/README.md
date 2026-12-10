# 作业1：基于 Jev 构建购物客服对话机器人（售前 / 售后 / 物流 / 退换货 多 Agent）

基于阿里云云端的 **Jev（TypeSafe System One 决策模型）** 构建，满足三点需求：

1. 用户可以输入购物相关提问，**非购物相关则回答「不知道」**；
2. 购物相关提问判断为 **售前 / 售后 / 物流 / 退换货** 四种类型之一；
3. **为每种类型单独定义一个 Agent** 进行回复。

## Jev 是什么

Jev 是 TypeSafe 推出的第一个 **System One 模型**：与生成式大模型不同，它不输出自然语言，
而是直接输出**带概率的结构化决策**（供代码分支、路由、排序）。三个核心原语：

| 原语 | 作用 | 返回 |
| --- | --- | --- |
| Noul | 是非判断 | 概率 0~1 |
| Choice | 多选一 | 选中项 + 每项概率 + 置信度 |
| Score | 量表打分 | 分值 + 每档概率 + 置信度 |

文档：https://docs.typesafe.ai

## 架构

```
用户输入
   │
   ▼
Jev 分类（1 次请求、2 个问题，并行求值）
   ├─ is_shopping : Noul  「这是否是一个购物相关的提问？」        → 概率 0~1
   └─ category    : Choice「这个购物提问属于哪一类？」
                     criteria = 售前 / 售后 / 物流 / 退换货        → 每类概率 + 置信度
   │
   ▼ 代码判断
   ├─ is_shopping 概率 < 0.5 ──────────────▶ 直接回答「不知道」
   │
   └─ 否则按 category.choice 路由到对应 Agent
          ├─ shopping_pre_sales     售前客服
          ├─ shopping_after_sales   售后客服
          ├─ shopping_logistics     物流客服
          └─ shopping_returns       退换货客服
          │
          ▼
     生成式回复（通义千问 / DeepSeek 等，失败退模板）
```

- **分类**用 Jev（决策模型），请求体/响应体见 [shopping_bot.py](shopping_bot.py) 的 `JevClassifier`。
- **回复**用生成式大模型 + 四个独立 Agent，每个类型在 `_SPECIALIST_INSTRUCTIONS` 里有独立人设与职责。

### 意图分类（两级降级）

| 优先级 | 来源 | 说明 |
| --- | --- | --- |
| 1 | `JevClassifier` | Jev 决策模型（Noul 判购物 + Choice 分四类） |
| 2 | `rule_classify` | 关键词规则，纯离线兜底，没配 key 也能跑 |

分类结果为「非购物」直接回「不知道」，不进入任何购物 Agent。

## 快速开始

需要 Python 3.10+。

```bash
pip install -r requirements.txt
```

交互模式：

```bash
python shopping_bot.py
```

非交互模式：

```bash
python shopping_bot.py --text "这款手机现在多少钱？"
python shopping_bot.py --text "我的快递到哪了？" --text "今天天气怎么样？"
```

内置演示（覆盖四种购物类型 + 一个非购物样例）：

```bash
python shopping_bot.py --demo
```

### 离线体验（无需任何 Key）

两把钥匙都不配时：分类退化为关键词规则，四类购物问题用模板回复，链路与真实模式一致，
因此装好依赖即可直接运行。

### 接入真实模型（两把钥匙）

复制 `.env.example` 为 `.env` 后填写：

- **`TYPESAFE_API_KEY`** 管「分类 / 路由」（Jev 决策模型，控制台 https://console.typesafe.ai/keys 获取）：

  ```dotenv
  TYPESAFE_API_KEY=tsk-xxxx
  ```

- **`OPENAI_API_KEY` / `DEEPSEEK_API_KEY`** 管「回复」（四个 Agent 的自然语言输出）。推荐阿里云通义千问：

  ```dotenv
  OPENAI_API_KEY=sk-xxxx
  OPENAI_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
  OPENAI_MODEL=qwen-plus
  ```

只配其中一把时各自降级：只有 Jev key → 分类走 Jev、回复走模板；只有 LLM key →
分类走规则、回复走大模型。任一步失败都会自动回退，不会中断。

## 文件说明

```
week17/作业1/
├─ shopping_bot.py      # 单文件实现（Jev 分类 + 四类 Agent + CLI）
├─ requirements.txt
├─ .env.example
└─ README.md
```

## 可扩展方向

- 把「分类 + 按类型分发」改成 conductor + `handoff` 的写法（参考 week15 的
  `agents_app/backend.py`），让分诊 Agent 自己决定交接给哪位客服 Agent；
- 给每个类型 Agent 增加工具（查订单、查库存、查物流单号），变成真正的工具型 Agent；
- 用 Jev 的 `confidence` / `probabilities` 做二次路由：低置信度时转人工或追问澄清；
- 增加多轮记忆（`session_id` + 历史上下文），让客服能结合上文回答。
