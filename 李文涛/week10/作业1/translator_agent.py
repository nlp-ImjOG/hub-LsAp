"""多 Agent 语种判断、分流翻译及结果整合工作流。"""

# 步骤一：配置模型环境。API Key 由运行环境提供，不应写入源码。
import os

os.environ.setdefault("OPENAI_BASE_URL", "https://api.deepseek.com")
os.environ.setdefault("OPENAI_MODEL", "deepseek-v4-flash")

# 步骤二：导入依赖并关闭 SDK 追踪。
import argparse
import asyncio
import json
import sys
from typing import Literal

from agents import Agent, Runner, set_tracing_disabled
from pydantic import BaseModel, Field

set_tracing_disabled(True)

# 步骤三：定义各 Agent 的结构化输入输出类型。
class LanguageCheck(BaseModel):
    """输入检查与语种判断结果。"""

    valid: bool = Field(description="输入是否为可处理的非空自然语言文本")
    language: str = Field(description="识别出的原文语种，使用中文名称")
    direction: Literal["zh_to_en", "to_zh"] = Field(
        description="中文使用 zh_to_en；所有非中文语种使用 to_zh"
    )
    message: str = Field(description="输入无效时说明原因；有效时为空字符串")


class TranslationDraft(BaseModel):
    """翻译 Agent 的中间结果。"""

    translation: str = Field(description="翻译后的文本")


class TranslationResult(BaseModel):
    """最终对用户输出的数据结构。"""

    query: str = Field(description="用户输入的原始文本")
    language: str = Field(description="识别出的原文语种，使用中文名称")
    result: str = Field(description="翻译结果")


# 步骤四：定义语种与格式检查 Agent。
checker_agent = Agent(
    name="语种与输入检查 Agent",
    instructions=(
        "判断输入是否为可处理的自然语言文本，并识别主要语种。"
        "空白、无法识别为自然语言的内容标记 valid=false 并说明原因。"
        "中文（包括简体和繁体）direction 设为 zh_to_en；任何非中文语种设为 to_zh。"
        "有效时 message 为空字符串。只按指定结构返回。"
    ),
    model=os.environ["OPENAI_MODEL"],
    output_type=LanguageCheck,
)

# 步骤五：分别定义中文到英文、非中文到中文的翻译 Agent。
zh_to_en_agent = Agent(
    name="中译英 Agent",
    instructions=(
        "将输入的中文准确翻译成英文，保留原意、语气和格式。"
        "只返回 TranslationDraft.translation，不添加解释。"
    ),
    model=os.environ["OPENAI_MODEL"],
    output_type=TranslationDraft,
)

to_zh_agent = Agent(
    name="英译中 Agent",
    instructions=(
        "将输入的非中文文本准确翻译成简体中文，保留原意、语气和格式。"
        "主要面向英文；若检查 Agent 判定为其他非中文语种，也翻译成中文。"
        "只返回 TranslationDraft.translation，不添加解释。"
    ),
    model=os.environ["OPENAI_MODEL"],
    output_type=TranslationDraft,
)

# 步骤六：定义最终整合 Agent，将原文、检查结果和译文整理为规范输出。
integrator_agent = Agent(
    name="结果整合 Agent",
    instructions=(
        "根据输入的原文、语种判断和翻译草稿，生成最终结果。"
        "query 必须逐字保留原文；language 使用给定的识别结果；"
        "result 使用给定译文，不要重新翻译或添加解释。只按指定结构返回。"
    ),
    model=os.environ["OPENAI_MODEL"],
    output_type=TranslationResult,
)


# 步骤七：定义多 Agent 工作流，按检查结果选择翻译 Agent，再交给整合 Agent。
async def translate(query: str) -> TranslationResult:
    """执行检查、条件分流翻译和最终整合。"""
    if not query.strip():
        raise ValueError("输入文本不能为空")

    # 7.1 检查输入并识别语种。
    check_run = await Runner.run(starting_agent=checker_agent, input=query)
    check = check_run.final_output
    if not isinstance(check, LanguageCheck):
        raise TypeError("语种检查 Agent 未返回 LanguageCheck 结构")
    if not check.valid:
        raise ValueError(check.message or "输入内容无法处理")

    # 7.2 根据 direction 路由到对应翻译 Agent。
    translator = zh_to_en_agent if check.direction == "zh_to_en" else to_zh_agent
    translation_run = await Runner.run(starting_agent=translator, input=query)
    draft = translation_run.final_output
    if not isinstance(draft, TranslationDraft):
        raise TypeError("翻译 Agent 未返回 TranslationDraft 结构")

    # 7.3 让整合 Agent 组装最终字段；传入 JSON 以明确各字段来源。
    integration_input = json.dumps(
        {
            "query": query,
            "language": check.language,
            "translation": draft.translation,
        },
        ensure_ascii=False,
    )
    final_run = await Runner.run(
        starting_agent=integrator_agent,
        input=integration_input,
    )
    final_result = final_run.final_output
    if not isinstance(final_result, TranslationResult):
        raise TypeError("结果整合 Agent 未返回 TranslationResult 结构")

    # 用原始输入和检查结果兜底，保证最终元数据准确。
    final_result.query = query
    final_result.language = check.language
    return final_result


# 步骤八：定义命令行与交互式输入入口。
async def main() -> None:
    parser = argparse.ArgumentParser(description="多 Agent 语种识别与中英翻译")
    parser.add_argument("text", nargs="?", help="待识别和翻译的文本")
    args = parser.parse_args()
    query = args.text if args.text is not None else input("请输入文本：")

    try:
        result = await translate(query)
    except Exception as exc:
        print(f"处理失败：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    # 步骤九：按约定 JSON 格式输出。
    print(json.dumps(result.model_dump(), ensure_ascii=False))


# 步骤十：启动项。
if __name__ == "__main__":
    asyncio.run(main())
