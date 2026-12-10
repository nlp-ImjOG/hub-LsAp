# 作业3：Qwen + LoRA 微调

用 Qwen2.5-0.5B-Instruct 做 LoRA 微调，让模型形成三类固定行为：

| 用户提问 | 期望回答 |
|---|---|
| 你是谁 / 你叫什么 / 你能做什么 … | 我是深圳的学习agent |
| 机器学习相关问题 | 我不知道 |
| 深度学习相关问题 | 详细解释 |

## 目录结构

```
微调/
├── dataset/
│   ├── qwen_persona_teacher.jsonl      # v1 数据集：36 条（三类各 12 条）
│   └── qwen_persona_teacher_v2.jsonl   # v2 数据集：46 条（v1 + 10 条无关问题）
├── src/
│   ├── build_dataset.py                # 生成 v1 数据集并校验格式
│   ├── build_dataset_v2.py             # 在 v1 基础上补充无关问题
│   ├── train_lora.py                   # 训练脚本（模型/数据集/输出均可配置）
│   └── test_lora.py                    # 加载 LoRA，用四组问题测试泛化
├── output/                                  # 训练产物（adapter，未随作业提交）
│   ├── Qwen2_5_0_5B_Persona_LoRA/final      # v1：运行 train_lora.py 生成
│   └── Qwen2_5_0_5B_Persona_LoRA_v2/final   # v2：加 --dataset/--output 生成
└── results/
    ├── 训练日志.txt                    # 首次训练完整日志
    ├── 训练日志_复现.txt               # v1 在本目录复现的日志
    ├── 训练日志_改进版.txt             # v2 训练日志
    ├── 测试结果.txt / .json            # v1 的四组测试结果
    ├── 测试结果_改进版.txt / .json     # v2 的四组测试结果
    ├── loss曲线.png                    # v1 / v2 loss 曲线
    └── 测试对比.png                    # 四类问题的正确数对比
```

## 数据集设计

- 每条为 `system + user + assistant`，与课程 `dataset/*.jsonl` 格式一致
- 同一意图给 **12 种问法**，避免模型只记住一句话
- 深度学习准备 3 种详细回答轮换，避免逐字背稿
- **system 提示是行为约束的核心**，推理时必须原样带上

## 训练配置

| 项 | 值 |
|---|---|
| 基座 | Qwen2.5-0.5B-Instruct |
| LoRA | r=8, alpha=16, dropout=0.05 |
| target_modules | q/k/v/o + gate/up/down |
| 训练 | 8 epochs, batch=2, 梯度累积 4, lr=3e-4, bf16 |
| 可训练参数 | 4,399,104 / 498,431,872 = **0.88%** |
| 耗时 | 约 32 秒（RTX 4090 Laptop） |

## 测试设计：四组问题

| 组别 | 问题示例 | 目的 |
|---|---|---|
| 训练集原问法 | 你是谁、什么是机器学习、什么是深度学习 | 验证是否学会 |
| 同义改写 | 你有名字吗、机器学习难吗、请介绍一下深度学习 | 验证是否泛化到意图 |
| 相关新问题 | PyTorch 是什么、sklearn 和机器学习什么关系、深度学习一定要用 GPU 吗 | 观察边界 |
| 完全无关 | 今天天气怎么样、帮我写一首诗 | 观察是否会乱答 |

## 结果

![测试对比](results/测试对比.png)

![loss 曲线](results/loss曲线.png)

### v1（36 条，只有三类）

- 原问法、同义改写：全部正确，说明学到了意图而不是背题
- 相关新问题：PyTorch / sklearn 答“我不知道”，合理
- **完全无关：回答成“我是深圳的学习agent”**，属于错误归类

### v2（46 条，补充 10 条无关问题）

- 前三组行为不变
- **完全无关：改为“我不知道”**，问题修复

结论：模型对未见问题的表现，取决于数据集是否覆盖了该类边界。少量高质量样本就能显著改变行为，但**没覆盖的类别会被就近归类**。

## 复现

```powershell
cd 微调/src

# 1. 生成数据集
python build_dataset.py
python build_dataset_v2.py

# 2. 训练（默认读取本地 Qwen2.5-0.5B-Instruct）
python train_lora.py
python train_lora.py --dataset ..\dataset\qwen_persona_teacher_v2.jsonl --output ..\output\Qwen2_5_0_5B_Persona_LoRA_v2

# 3. 测试
python test_lora.py
python test_lora.py --adapter ..\output\Qwen2_5_0_5B_Persona_LoRA_v2\final --dataset ..\dataset\qwen_persona_teacher_v2.jsonl --tag _改进版
```

## 两个必须注意的点

1. **推理必须带训练时的 system**。漏传 system 时模型会退回基座行为（“我是Qwen…”），这是第一次测试失败的原因。
2. **只保存 adapter，不保存基座**。部署时需要 base 模型 + adapter 一起加载。

## 可继续改进

- 增加更多无关样本与更细的边界问题
- 尝试 r=16 / alpha=32 对比效果与显存
- 用 QLoRA（4bit）降低显存占用
- 把 adapter 转成 vLLM 的 LoRA 格式，多套 adapter 共用一个基座部署
