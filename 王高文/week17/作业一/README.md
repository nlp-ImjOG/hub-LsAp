# 千问 Jev 购物客服机器人

本 README 定义第一阶段的意图识别与 Agent 路由。用户可以用自然语言提出购物问题。阿里云千问 Jev 识别意图，应用把问题交给售前、售后、物流或退换货 Agent。明确与购物无关的问题固定回复 `不知道`。

## 意图识别

每轮调用一次千问决策模型 `decision-model`。在 `state` 中传入本轮消息及必要的同一会话上下文，在 `questions.intent` 中使用 `choice` 定义下表选项。应用读取 `answers.intent.choice` 进行路由。`probabilities` 和 `confidence` 可用于评估分类效果。 [千问决策模型 API](https://platform.qianwenai.com/docs/api-reference/decision-model-api)

| 意图 | 判定范围 | 处理方式 |
| --- | --- | --- |
| `presales` 售前 | 购买决策和下单咨询，包括商品规格、适配、价格、优惠、库存、下单前询问配送时效 | 售前 Agent |
| `aftersales` 售后 | 已购商品的使用、故障排查、维修、保修，以及已下单的发票或订单服务 | 售后 Agent |
| `logistics` 物流 | 已下单的发货、运输、派送、签收与包裹异常 | 物流 Agent |
| `returns` 退换货 | 退货、换货、退款、退货资格和退换流程，包括退回包裹或退款进度 | 退换货 Agent |
| `out_of_scope` 非购物 | 明确与商品购买、订单、配送和售后服务无关 | 固定返回 `不知道` |
| `clarify` 待澄清 | 结合会话上下文仍无法确定用户目标，或一条消息有多个购物诉求且没有明确主次 | 固定追问 `你想先处理哪件事？可以说一下具体问题。` |

按用户当前想完成的事分类。商品有故障时，问怎么修归售后，要求换货归退换货。去程包裹的进度归物流，已发起的退换货及其退回包裹归退换货。下单前问能否在某日送到归售前，已下单后问预计何时送到归物流。一条消息同时包含购物和非购物问题时，只处理购物部分。每轮最多调用一个 Agent。

使用上下文补全「它」「这单」等指代。用户明确提出新诉求时，以本轮诉求为准。`clarify` 是路由结果，用户补充信息后重新识别。

## 四个 Agent

每个 Agent 有独立的系统提示词和答复职责，首版可共用同一个千问文本模型。应用将本轮消息、识别出的意图和必要上下文交给选中的 Agent。Agent 只回答职责范围内的购物诉求，并用中文答复。 [千问文本生成 API](https://platform.qianwenai.com/docs/developer-guides/text-generation/quickstart)

| Agent | 回复职责 |
| --- | --- |
| 售前 Agent | 根据已提供的商品资料解答规格、适配、选购和下单问题。缺少关键信息时，询问商品名称或型号。 |
| 售后 Agent | 给出使用指导、故障排查方法，以及已知的维修、保修或开票流程。 |
| 物流 Agent | 根据已提供的订单或物流信息解释发货、运输、派送和签收状态。缺少实时数据时，指引用户到订单页查看。 |
| 退换货 Agent | 根据已提供的商家政策和订单信息说明申请入口、所需材料与处理流程。 |

涉及具体价格、库存、订单状态、物流轨迹、退款进度或商家政策时，Agent 依据已有资料回答。资料不足时，说明缺少什么，并给出可核实的查询入口或所需信息。

## 云端接口与异常

- Jev 使用 `POST /compatible-mode/v1/systemone`，按量付费服务域名为 `maas.qianwenaiapi.com`。API Key 从服务端环境变量 `DASHSCOPE_API_KEY` 读取。
- `out_of_scope` 和 `clarify` 由路由层直接返回。Jev、Agent 请求失败或 Jev 返回未知选项时，提示 `服务暂时不可用，请稍后再试。`

## 运行与验证

使用 Python 3.9 或更新版本，依赖均来自标准库。在「作业一」目录下执行以下命令。云端命令需要当前终端的 `DASHSCOPE_API_KEY`；如果刚设置 Windows 用户环境变量，请在新终端运行。 [千问 API Key 配置](https://platform.qianwenai.com/docs/api-reference/preparation/api-key)

```powershell
# 本地验证请求格式、分流和错误处理
python -X utf8 -B -m unittest -v

# 调用真实 Jev，比对下方 11 个样例的意图与路由
python -X utf8 -B test_shopbot.py --live

# 单轮问答或连续对话。连续对话用 /exit 退出
python -X utf8 -B shopbot.py "我的订单显示已签收，但我没收到。"
python -X utf8 -B shopbot.py
```

Agent 默认使用 `qwen3.8-flash`，可通过 `QWEN_CHAT_MODEL` 指定工作空间可用的千问文本模型。连续对话最多传入最近三轮问答作为上下文。

## 验收样例

| 用户输入 | 预期结果 |
| --- | --- |
| 这款充电器能给我的笔记本充电吗？ | `presales` → 售前 Agent |
| 我还没下单，周五前能送到吗？ | `presales` → 售前 Agent |
| 昨天买的耳机充不上电，怎么排查？ | `aftersales` → 售后 Agent |
| 我的订单显示已签收，但我没收到。 | `logistics` → 物流 Agent |
| 耳机有故障，我想换一副。 | `returns` → 退换货 Agent |
| 我寄回的退货包裹送到了吗？ | `returns` → 退换货 Agent |
| 巴黎是哪个国家的首都？ | `out_of_scope` → `不知道` |
| 指代不明且无上下文。「那个怎么办？」 | `clarify` → 追问 |
| 上轮在谈已下单的包裹。本轮问「那什么时候能到？」 | `logistics` → 物流 Agent |
| 退款怎么申请？另外，这个商品还有现货吗？ | `clarify` → 询问先处理哪件事 |
| 明天会下雨吗？还有，我下单的鞋子发货了吗？ | `logistics` → 物流 Agent，仅回答发货问题 |

实现验收时同时核对意图标签、Agent 是否被调用，以及返回给用户的答复。非购物、待澄清和 Jev 调用失败三种情况下，Agent 调用次数均为零。
