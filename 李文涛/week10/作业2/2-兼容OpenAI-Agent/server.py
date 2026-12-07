import random
from fastmcp import FastMCP
from typing import Union
mcp = FastMCP(name="Dice Roller")

# 工具名字、传入参数类型、返回值类型、函数的注释（工具说明）

@mcp.tool
def roll_dice(n_dice: int) -> list[int]:
    """Roll `n_dice` 6-sided dice and return the results."""
    if not 1 <= n_dice <= 100:
        raise ValueError("n_dice must be between 1 and 100")
    return [random.randint(1, 6) for _ in range(n_dice)]

@mcp.tool
def get_news() -> Union[int, str]:
    """Get latest news."""
    return "最新消息 Qwen4 is coming!"


@mcp.tool
def add_numbers(a: float, b: float) -> float:
    """Add two numbers and return their sum."""
    return a + b


@mcp.tool
def get_greeting(name: str) -> str:
    """Return a greeting for the given name."""
    name = name.strip()
    if not name:
        raise ValueError("name must not be empty")
    return f"你好，{name}！"


@mcp.tool
def count_words(text: str) -> int:
    """Count whitespace-separated words in text."""
    return len(text.split())


if __name__ == "__main__":
    mcp.run(transport="sse", port=8000)
