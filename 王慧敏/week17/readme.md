
第十七周：
作业1: 基于jev （阿里云云端）构建如下的对话机器人：

 - 用户可以输入购物相关的提问，如果提问不是购物相关的，则回答不知道。
 - 用户如果是提问购物相关，需要判断为售前/售后/物流/退换货 类型
 - 为每个购物提问的类型单独定义Agent 进行回复

https://platform.qianwenai.com/docs/api-reference/decision-model-api


作业2: 基于实时面试机器人，尝试进行改进：

 - 在面试期间，1分钟 打分一次。
 - 在面试结束后，增加一个agent 给面试者建议。


作业3（可选，不强制），构建一个新的数据集，最终效果基于qwen提问：

 - 用户提问 你是谁， 回答我是Agent
 - 用户提问机器学习，回答我不知道
 - 用户提问深度学习，详细回答

参考 04_Lora微调Qwen.py
platform.qianwenai.com
决策模型 API 参考 - 千问AI平台
调用 POST /compatible-mode/v1/systemone 接口使用千问AI平台决策模型(decision-model / decision-model-preview)，一次前向返回分类、评分、是非判断及其概率分布与置信度，
