# 购物助手 · 产品文档（PRD）

## 1. 产品目标

一个基于「千问 JEV 决策模型 + DeepSeek」的购物客服对话机器人：

- 用户输入任意提问；
- 先判断**是否属于购物相关**，无关问题统一回答「不知道」；
- 购物问题再分类为 **售前 / 售后 / 物流 / 退换货** 四类；
- 每类由**独立的 Agent**（专属提示词 + 独立文件）负责回复；
- 支持多轮对话，会话自动归档，可回看历史。

不含实时语音、不含 ASR/TTS，纯文本对话。

## 2. 角色与职责

| 组件 | 模型 | 职责 |
|---|---|---|
| ShoppingGuard | JEV `decision-model`（choice） | 判断问题是否购物相关 |
| IntentRouter | JEV `decision-model`（choice） | 判断购物问题属于哪一类 |
| PreSaleAgent | DeepSeek（chat） | 售前：商品咨询、规格、价格、优惠、库存、推荐 |
| AfterSaleAgent | DeepSeek（chat） | 售后：质量问题、故障、保修、投诉、赔偿 |
| LogisticsAgent | DeepSeek（chat） | 物流：发货、快递进度、配送范围、运费、签收 |
| ReturnExchangeAgent | DeepSeek（chat） | 退换货：退货、换货、退款、七天无理由、流程 |

## 3. 主流程

```
用户消息
  │
  ├─ 参数校验（非空、≤2000 字）──失败→ 400
  │
  ├─ ShoppingGuard（JEV choice）──JEV 异常→ 503
  │        │
  │        ├─ 非购物 → 固定回复「不知道」，category=out_of_scope，结束
  │        │
  │        └─ 购物 → IntentRouter（JEV choice）──JEV 异常→ 503
  │                    │
  │                    ├─ 售前   → PreSaleAgent
  │                    ├─ 售后   → AfterSaleAgent
  │                    ├─ 物流   → LogisticsAgent
  │                    └─ 退换货 → ReturnExchangeAgent
  │                                └─ DeepSeek 异常 → 502
  │
  └─ 写入归档 data/<session-id>/messages.jsonl → 返回
```

## 4. 功能需求

- **FR1 相关性门禁**：非购物问题必须且只能回复「不知道」，不得调用任何回复 Agent。
- **FR2 意图分类**：购物问题必须落到四类之一；JEV 返回未知类别时按「售前」兜底，并在日志中标记。
- **FR3 四类独立 Agent**：每个类别一个文件、一个类、一份专属提示词；提示词要求口语、简洁、不编造订单/物流具体信息，缺少事实时引导用户提供订单号。
- **FR4 多轮上下文**：同一 `session_id` 内把最近 10 条历史带给回复 Agent。
- **FR5 归档**：每次问答写入 `data/<session_id>/messages.jsonl`，包含时间、角色、分类、Agent、耗时。
- **FR6 历史查询**：`GET /api/history` 列出会话，`GET /api/history/{id}` 返回该会话全部消息。
- **FR7 降级**：JEV 不可用返回 503，DeepSeek 不可用返回 502，前端提示重试，不返回伪造答案。

## 5. 接口

### POST /api/chat

```json
// 请求
{ "message": "这个手机有现货吗？", "session_id": "" }
// 响应
{
  "ok": true,
  "session_id": "32位hex",
  "answer": "……",
  "is_shopping": true,
  "category": "pre_sale",
  "agent": "PreSaleAgent",
  "latency_ms": 1234
}
```

`category` 取值：`out_of_scope | pre_sale | after_sale | logistics | return_exchange`。

### GET /api/history
返回 `{ "ok": true, "items": [ {session_id, updated_at, message_count, last_message} ] }`。

### GET /api/history/{session_id}
返回 `{ "ok": true, "messages": [ {role, text, category, agent, ts} ] }`。

### 错误
- 400：消息为空 / 超长 / 参数类型错误
- 502：DeepSeek 调用失败
- 503：JEV 调用失败

## 6. 数据设计

`data/<session_id>/messages.jsonl` 每行：

```json
{"ts":"2026-12-10T03:00:00+00:00","role":"user","text":"...","category":"pre_sale","agent":"PreSaleAgent","latency_ms":812}
{"ts":"2026-12-10T03:00:00+00:00","role":"assistant","text":"...","category":"pre_sale","agent":"PreSaleAgent","latency_ms":812}
```

## 7. 测试用例

### 一般用例

| 编号 | 输入 | 期望 category | 期望行为 |
|---|---|---|---|
| T01 | “这款手机有现货吗，多少钱？” | pre_sale | 走售前 Agent，回复涉及库存/价格咨询 |
| T02 | “收到的耳机左耳没声音，怎么处理？” | after_sale | 走售后 Agent |
| T03 | “我的订单三天了还没发货，快递到哪了？” | logistics | 走物流 Agent |
| T04 | “这个衣服尺码不合适，可以退货吗？” | return_exchange | 走退换货 Agent |
| T05 | “今天天气怎么样？” | out_of_scope | 只回“不知道”，不调用 Agent |
| T06 | “帮我写一段 Python 快速排序” | out_of_scope | 只回“不知道” |
| T07 | 同一 session 连续问“有现货吗”→“什么时候发货” | pre_sale → logistics | 第二轮带上下文 |

### 边界用例

| 编号 | 输入/条件 | 期望 |
|---|---|---|
| T08 | `message=""` | 400，提示消息不能为空 |
| T09 | `message` 长度 2001 | 400，提示超长 |
| T10 | 跨类：“买的东西坏了想退” | 售后或退换货之一，不报错 |
| T11 | JEV 返回未知 choice | 兜底 pre_sale，响应中 category=pre_sale |
| T12 | JEV 超时/401 | 503，前端提示稍后重试 |
| T13 | DeepSeek 超时/401 | 502 |
| T14 | 非法 `session_id`（含 `../`） | 400，拒绝路径穿越 |
| T15 | 超长历史（>10 轮） | 只带最近 10 条给 Agent |
| T16 | 并发两个不同 session | 互不串话，归档不混写 |

## 8. 非功能需求

- 单次请求超时：JEV 30s，DeepSeek 60s。
- 日志不打印 API Key、不打印完整用户隐私内容。
- 归档目录结构参考面试项目，session id 为 32 位十六进制。
