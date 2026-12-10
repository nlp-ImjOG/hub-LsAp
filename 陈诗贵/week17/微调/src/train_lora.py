# -*- coding: utf-8 -*-
"""作业3：Qwen + LoRA 微调（身份 / 机器学习 / 深度学习）。

用法：
    python train_lora.py --model C:\\Users\\abroad\\.cache\\models\\Qwen2.5-0.5B-Instruct
"""
import argparse
import json
from pathlib import Path

import torch
import transformers
from datasets import load_dataset
from peft import LoraConfig, TaskType, get_peft_model
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    DataCollatorForSeq2Seq,
    Trainer,
    TrainingArguments,
)

BASE = Path(__file__).resolve().parent.parent
DEFAULT_DATASET = BASE / 'dataset' / 'qwen_persona_teacher.jsonl'
DEFAULT_OUTPUT = BASE / 'output' / 'Qwen2_5_0_5B_Persona_LoRA'
DEFAULT_MODEL = r'C:\Users\abroad\.cache\models\Qwen2.5-0.5B-Instruct'
MAX_LENGTH = 512
TARGET_MODULES = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]


def model_kwargs(dtype):
    """transformers 4.x 用 torch_dtype，5.x 改成 dtype。"""
    key = 'torch_dtype' if transformers.__version__.startswith('4.') else 'dtype'
    return {key: dtype, 'low_cpu_mem_usage': True}


def read_system_prompt(dataset_path):
    """训练和推理必须使用同一段 system，直接从数据集第一条读取。"""
    with open(dataset_path, 'r', encoding='utf-8') as stream:
        return json.loads(stream.readline())['messages'][0]['content']


def tokenize_example(example, tokenizer):
    """完整编码对话，仅对 assistant 回复计算 loss。"""
    messages = example['messages']
    if not isinstance(messages, list) or not messages:
        raise ValueError('每条数据都应包含非空的 messages 列表。')
    if messages[-1].get('role') != 'assistant':
        raise ValueError('每条对话都应以 assistant 回复结束。')

    input_ids = tokenizer.apply_chat_template(
        messages, tokenize=True, add_generation_prompt=False, return_dict=False,
    )
    labels = [-100] * len(input_ids)
    start_ids = tokenizer.encode('<|im_start|>assistant\n', add_special_tokens=False)
    im_end_id = tokenizer.convert_tokens_to_ids('<|im_end|>')
    start_len = len(start_ids)

    i = 0
    while i < len(input_ids):
        if input_ids[i:i + start_len] == start_ids:
            begin = i + start_len
            end = begin
            while end < len(input_ids) and input_ids[end] != im_end_id:
                end += 1
            if end < len(input_ids):
                end += 1
            labels[begin:end] = input_ids[begin:end]
            i = end
        else:
            i += 1

    input_ids = input_ids[-MAX_LENGTH:]
    labels = labels[-MAX_LENGTH:]
    if all(label == -100 for label in labels):
        raise ValueError('截断后没有可训练的 assistant 回复。')
    return {'input_ids': input_ids, 'labels': labels}


def ask(model, tokenizer, question, system_prompt):
    """推理时带上训练用的 system，保证上下文结构一致。"""
    messages = [{'role': 'system', 'content': system_prompt}, {'role': 'user', 'content': question}]
    inputs = tokenizer.apply_chat_template(
        messages, tokenize=True, add_generation_prompt=True,
        return_dict=True, return_tensors='pt',
    ).to(model.device)
    with torch.inference_mode():
        outputs = model.generate(**inputs, max_new_tokens=96, do_sample=False)
    return tokenizer.decode(outputs[0][inputs['input_ids'].shape[-1]:], skip_special_tokens=True).strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', default=DEFAULT_MODEL)
    parser.add_argument('--dataset', default=str(DEFAULT_DATASET))
    parser.add_argument('--output', default=str(DEFAULT_OUTPUT))
    parser.add_argument('--epochs', type=int, default=8)
    args = parser.parse_args()

    dataset_path = Path(args.dataset)
    output_dir = Path(args.output)
    system_prompt = read_system_prompt(dataset_path)
    print(f'基座模型：{args.model}')
    print(f'数据集：{dataset_path}')
    print(f'数据条数：{sum(1 for _ in open(dataset_path, encoding="utf-8"))}')

    tokenizer = AutoTokenizer.from_pretrained(args.model, trust_remote_code=True)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token

    use_bf16 = torch.cuda.is_available() and torch.cuda.is_bf16_supported()
    dtype = torch.bfloat16 if use_bf16 else (torch.float16 if torch.cuda.is_available() else torch.float32)

    dataset = load_dataset('json', data_files=str(dataset_path), split='train')
    tokenized = dataset.map(
        lambda example: tokenize_example(example, tokenizer),
        remove_columns=dataset.column_names,
    )

    model = AutoModelForCausalLM.from_pretrained(args.model, **model_kwargs(dtype))
    model.config.use_cache = False
    model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(
        task_type=TaskType.CAUSAL_LM,
        target_modules=TARGET_MODULES,
        inference_mode=False,
        r=8,
        lora_alpha=16,
        lora_dropout=0.05,
    ))
    model.print_trainable_parameters()

    trainer = Trainer(
        model=model,
        args=TrainingArguments(
            output_dir=str(output_dir),
            per_device_train_batch_size=2,
            gradient_accumulation_steps=4,
            num_train_epochs=args.epochs,
            learning_rate=3e-4,
            lr_scheduler_type='cosine',
            warmup_ratio=0.05,
            logging_steps=5,
            save_strategy='no',
            gradient_checkpointing=True,
            bf16=use_bf16,
            fp16=torch.cuda.is_available() and not use_bf16,
            report_to='none',
            seed=42,
        ),
        train_dataset=tokenized,
        data_collator=DataCollatorForSeq2Seq(
            tokenizer=tokenizer, model=model, padding=True, label_pad_token_id=-100,
        ),
    )
    trainer.train()

    model.eval()
    model.config.use_cache = True
    final_dir = output_dir / 'final'
    trainer.save_model(str(final_dir))
    tokenizer.save_pretrained(final_dir)
    print(f'LoRA 已保存：{final_dir}')

    # 训练后立即用同一 system 做一次快速自检。
    for question in ['你是谁', '什么是机器学习', '什么是深度学习']:
        print(f'问：{question}\n答：{ask(model, tokenizer, question, system_prompt)}\n')


if __name__ == '__main__':
    main()
