# -*- coding: utf-8 -*-
"""改进版数据集：在 v1 基础上补充「完全无关问题 → 我不知道」。

v1 只有身份 / 机器学习 / 深度学习三类，模型遇到无关问题会错误归到身份类。
补充 10 条无关样本后，无关问题统一收敛到「我不知道」。
"""
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
SRC = BASE / 'dataset' / 'qwen_persona_teacher.jsonl'
OUT = BASE / 'dataset' / 'qwen_persona_teacher_v2.jsonl'

UNRELATED_QUESTIONS = [
    "今天天气怎么样",
    "帮我写一首诗",
    "推荐一部好看的电影",
    "北京到上海有多远",
    "红烧肉怎么做",
    "明天股票会涨吗",
    "给我讲个笑话",
    "帮我把这句话翻译成英文",
    "你最喜欢的颜色是什么",
    "怎么提高睡眠质量",
]

rows = []
with SRC.open('r', encoding='utf-8') as stream:
    for line in stream:
        rows.append(json.loads(line))

system_prompt = rows[0]['messages'][0]['content']
for question in UNRELATED_QUESTIONS:
    rows.append({
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user', 'content': question},
            {'role': 'assistant', 'content': '我不知道'},
        ]
    })

with OUT.open('w', encoding='utf-8') as stream:
    for record in rows:
        stream.write(json.dumps(record, ensure_ascii=False) + '\n')

print(f'已写入 {OUT}')
print(f'总条数：{len(rows)}（v1 {len(rows) - len(UNRELATED_QUESTIONS)} + 无关 {len(UNRELATED_QUESTIONS)}）')
