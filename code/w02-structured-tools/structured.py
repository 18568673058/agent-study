r"""W2：结构化输出 + 校验 + 失败重试。

跑法：
    cd code\w02-structured-tools
    ..\.venv\Scripts\python.exe structured.py

核心认知：
    模型只保证「JSON 语法正确」，不保证「字段名对、类型对、值合理」。
    校验是我的责任，不是模型的责任。

本文件里「校验失败 → 把错误告诉模型 → 让它重试」这个循环，
就是 W3 Agent 循环的骨架。W3 只是把「校验对象」从发票换成工具调用参数。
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
MAX_TRIES = 2


class Invoice(BaseModel):
    """一张报销单。

    为什么每个字段都写 Field(description=...)：
        这些描述会进 JSON Schema，等于第二次向模型解释字段含义。
        prompt 说一遍、schema 再说一遍，答错率明显下降。
    """

    amount: float = Field(description="金额，单位元，只填数字，不要带单位或引号")
    category: Literal["差旅", "办公", "其他"] = Field(description="费用类别，三选一")
    date: str = Field(description="发生日期，格式 YYYY-MM-DD")
    need_approval: bool = Field(description="是否需要人工审批，布尔值")


SYSTEM_PROMPT = (
    "你是报销信息抽取器。只输出 json，不要任何解释文字、不要 markdown 代码块。"
    "字段要求："
    "amount 是数字；"
    "category 只能是 差旅 / 办公 / 其他 之一；"
    "date 格式 YYYY-MM-DD，原文没写年份就按 2026 年补；"
    "need_approval 是布尔值 true 或 false。"
)


def extract_once(client, text: str, error_hint: str = ""):
    """调一次模型，返回 (原始文本, usage)。

    error_hint 非空时，作为一条额外的 user 消息追加进去——
    这是"让模型看见自己错在哪"的唯一办法。
    """
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": text},
    ]

    if error_hint:
        messages.append(
            {
                "role": "user",
                "content": f"上次输出不合格：{error_hint}\n请修正后重新输出 json。",
            }
        )

    resp = client.chat.completions.create(
        model=MODEL,
        messages=messages,
        # json_object 只保证「是合法 JSON」，不保证字段和类型。
        # 严格 schema 模式（json_schema）各家支持不一，先不用——正好逼自己把校验写牢。
        response_format={"type": "json_object"},
        temperature=0,  # 抽取任务不需要创造性，稳定比有趣重要
    )

    return resp.choices[0].message.content, resp.usage


def run(client, text: str):
    print("=" * 62)
    print(f"输入：{text}")

    error_hint = ""
    raw = ""
    total_prompt = 0

    for attempt in range(1, MAX_TRIES + 1):
        try:
            raw, usage = extract_once(client, text, error_hint)
            total_prompt += usage.prompt_tokens
        except OpenAIError as e:
            print(f"第 {attempt} 次调用失败：{type(e).__name__}: {str(e)[:80]}")
            continue

        print(f"第 {attempt} 次原始输出：{raw}")

        try:
            invoice = Invoice.model_validate_json(raw)
        except ValidationError as e:
            # 关键：不崩溃，也不静默跳过，而是把错误留下来，下一轮当提示回传。
            # 模型看到 "amount: Input should be a valid number" 通常就能自己改对。
            print(f"第 {attempt} 次校验失败：")
            for err in e.errors():
                print(f"    - {'.'.join(str(x) for x in err['loc'])}: {err['msg']}")
            error_hint = str(e)
            continue

        print("校验通过 →", invoice)
        print(
            f"    amount 类型 = {type(invoice.amount).__name__}"
            "（模型可能给字符串，是 Pydantic 帮你转的）"
        )
        print(f"    need_approval 类型 = {type(invoice.need_approval).__name__}")
        print(f"    累计 prompt_tokens = {total_prompt}")
        return invoice

    print(f"两次都失败。最后一次原始输出：{raw}")
    print(f"累计 prompt_tokens = {total_prompt}  ← 失败也照样计费，这就是重试的代价")
    return None


def main():
    if not API_KEY:
        raise SystemExit("没读到 DEEPSEEK_API_KEY，检查 .env")

    client = OpenAI(api_key=API_KEY, base_url=BASE_URL, timeout=60)

    # 用例 1：信息完整的正常输入
    run(client, "11月25号打车去客户那边，花了86.5，回来报销")

    # 用例 2：信息严重不足。看它是老实说不知道，还是瞎编一个金额
    run(client, "上次那个钱报了没")

    # 用例 3：故意刁难。日期不规范、金额是中文数字还带"块"
    run(client, "上个月底买了两包 A4 纸，一共六十七块八，需要领导签字")


if __name__ == "__main__":
    main()
