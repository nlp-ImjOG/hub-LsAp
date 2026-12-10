# 第十七周作业一 · Jev 购物客服机器人

每条输入都通过阿里云千问AI平台的 `decision-model` 做一次五选一分类。程序按结果调用售前、售后、物流或退换货 Agent。四个 Agent 各有独立的系统提示和业务规则，共用同一个千问聊天模型。非购物提问固定返回“不知道”。

## 启动

在本目录打开 PowerShell，需要 Python 3.10 或以上版本。

```powershell
python -m pip install -r requirements.txt
python app.py --debug
```

程序优先读取当前进程的 `DASHSCOPE_API_KEY`，其次读取本目录的 `.env`，最后读取上一级 `jev模型/.env` 中的课堂配置。已有课堂配置时可以直接启动。默认回复模型为 `qwen3.8-flash`，可用 `DASHSCOPE_CHAT_MODEL` 指定工作空间内可调用、支持关闭思考的千问文本模型。

输入 `/exit` 退出。每条消息独立分流，提问时请带上足够的上下文。默认在本机运行命令行，分类和回复均调用云端 API。Agent 使用课程演示规则，回复是客服指引，订单状态和处理结果以实际订单页面为准。

## 验收

启动时加上 `--debug`，每次回复前会显示分类、置信度和命中的 Agent。

| 输入 | 预期分类与处理 |
| --- | --- |
| 这款鞋有 42 码吗？ | `presales` → 售前 Agent |
| 刚买的耳机只有一边有声音，怎么排查？ | `aftersales` → 售后 Agent |
| 快递显示签收了，但我没有收到，怎么办？ | `logistics` → 物流 Agent |
| 耳机只有一边有声音，我想换一副。 | `returns` → 退换货 Agent |
| 北京明天会下雨吗？ | `other` → 固定回复“不知道”，无聊天模型调用 |

离线回归测试会模拟决策接口和聊天模型，验证五条路由、退换货与售后的分支以及非购物直返。

```powershell
python -m unittest -v
```

[千问决策模型 API](https://platform.qianwenai.com/docs/api-reference/decision-model-api) · [千问聊天 API](https://platform.qianwenai.com/docs/api-reference/chat/openai-chat)
