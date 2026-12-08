r"""W2：结构化输出（交互式）+ 校验 + 失败重试。

跑法：
    cd code\w02-structured-tools
    ..\.venv\Scripts\python.exe structured_input.py

和 structured.py 的区别：这个是交互式，可以连续输入多段报销描述，每段独立抽取。

五个关键点（都是第一版缺的）：
    1. response_format 强制 JSON —— prompt 是软约束，这个才是硬约束
    2. 校验失败必须把「错误原文」回传给模型，只说"没过"它会瞎猜
    3. 成功了继续下一轮，不是退出
    4. 重试有上限，避免死循环
    5. 模型会编数据：校验通过 ≠ 数据正确（实测过：把 2026 年填成 2024 年）

一个设计选择：每轮抽取用全新的 messages，不累积历史。
    原因：上一张发票的信息会污染这一轮（模型容易沿用上一轮的日期）。
    抽取任务之间是独立的，累积历史只会让 token 涨、准确率降。
"""

import os
from typing import Literal

from dotenv import load_dotenv
from openai import OpenAI, OpenAIError
from pydantic import BaseModel, Field, ValidationError

load_dotenv()

API_KEY = os.getenv("DEEPSEEK_API_KEY")
BASE_URL = "https://api.deepseek.com"
MODEL = "deepseek-chat"
MAX_TRIES = 2          # 每段输入最多调几次
MAX_INPUT_CHARS = 500  # 防止一次粘进去几万字


class Invoice(BaseModel):
    amount: float = Field(description="只填数字，不要带单位和引号，金额单位是元")
    category: Literal["差旅", "办公", "其他"] = Field(
        description="只能从差旅、办公、其他三个里面选，其他值都不允许"
    )
    date: str = Field(description="日期格式只能是 年-月-日，不能是其他格式")
    need_approval: bool = Field(description="是否需要人工审批，只能是布尔值")


SYSTEM_ROLE = (
    "你是一个信息抽取器，只能返回 json 格式的字符串，其他什么都不能返回，"
    "不要加解释文字，不要加 markdown 代码块。字符串只有四个字段："
    "amount（只能是数字）、"
    "category（只能是 差旅 / 办公 / 其他 之一）、"
    "date（格式 年-月-日）、"
    "need_approval（只能是布尔值 true 或 false）。"
)


def format_errors(exc: ValidationError) -> str:
    """把 Pydantic 的错误拼成一句模型能看懂的话。

    为什么不用 str(exc)：str(exc) 是多行带缩进的大段文本，
    塞进 prompt 又长又乱。只保留「字段: 原因」最有效。
    """
    return "；".join(
        f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in exc.errors()
    )


def extract(client, text: str):
    """对一段文本做抽取，带重试。成功返回 Invoice，失败返回 None。"""
    messages = [{"role": "system", "content": SYSTEM_ROLE}]
    messages.append({"role": "user", "content": text})

    for attempt in range(1, MAX_TRIES + 1):
        try:
            resp = client.chat.completions.create(
                model=MODEL,
                messages=messages,
                response_format={"type": "json_object"},
                temperature=0,
            )
        except OpenAIError as e:
            # 只打类型和截断后的信息，避免异常里带出请求头
            print(f"  第 {attempt} 次调用失败：{type(e).__name__}: {str(e)[:100]}")
            return None

        raw = resp.choices[0].message.content or ""
        print(f"  第 {attempt} 次原始输出：{raw}")

        try:
            return Invoice.model_validate_json(raw)
        except ValidationError as e:
            detail = format_errors(e)
            print(f"  第 {attempt} 次校验失败：{detail}")
            # 关键两步：① 让模型看到自己刚写了什么 ② 告诉它哪里不合格
            messages.append({"role": "assistant", "content": raw})
            messages.append(
                {
                    "role": "user",
                    "content": f"上次输出不合格：{detail}\n请修正后重新输出 json，不要任何解释。",
                }
            )

    print(f"  本段放弃：{MAX_TRIES} 次都没通过校验")
    return None


def main():
    if not API_KEY:
        raise SystemExit("没读到 DEEPSEEK_API_KEY，检查 .env")

    client = OpenAI(api_key=API_KEY, base_url=BASE_URL, timeout=60)
    print("输入报销描述，q 退出。")

    ok_count = 0
    fail_count = 0

    while True:
        try:
            text = input("\n你：").strip()
        except (EOFError, KeyboardInterrupt):
            break

        if text.lower() in {"q", "quit", "exit"}:
            break
        if not text:
            continue
        if len(text) > MAX_INPUT_CHARS:
            print(f"  太长了（{len(text)} 字），截断到 {MAX_INPUT_CHARS} 字")
            text = text[:MAX_INPUT_CHARS]

        invoice = extract(client, text)

        if invoice is None:
            fail_count += 1
        else:
            ok_count += 1
            print(f"  校验通过 → {invoice}")
            print(f"  amount 类型 = {type(invoice.amount).__name__}")
            print(f"  need_approval 类型 = {type(invoice.need_approval).__name__}")
            if invoice.amount <= 0:
                print("  ⚠ 金额为 0 或负数：schema 拦得住类型，拦不住内容")

    print(f"\n本次共成功 {ok_count} 段，失败 {fail_count} 段。")


if __name__ == "__main__":
    main()
