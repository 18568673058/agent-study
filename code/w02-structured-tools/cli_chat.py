r"""W2：Function Calling（单工具）。

跑法：
    cd code\w02-structured-tools
    ..\.venv\Scripts\python.exe cli_chat.py

一个必须先破的误解：
    模型不执行工具。它只是「说」它想调哪个工具、参数是什么，
    真正执行的是我的代码。所以叫"工具调用请求"更准确。

完整的四步（缺一步都跑不通）：
    1. 请求时带上 tools 定义（Pydantic 的 model_json_schema 生成）
    2. 响应里 content 是空的，真正的信息在 message.tool_calls
    3. 解析 arguments（是 JSON 字符串，不是 dict）→ 校验 → 执行
    4. 把「assistant 的 tool_calls 消息」+「role=tool 的结果」追加进历史，再请求一次
"""

import json
import os
from typing import Literal

from dotenv import load_dotenv
from openai import OpenAI, OpenAIError
from pydantic import BaseModel, Field, ValidationError

load_dotenv()

API_KEY = os.getenv("DEEPSEEK_API_KEY")
BASE_URL = "https://api.deepseek.com"
MODEL = "deepseek-chat"
MAX_ROUNDS = 3  # 最多几轮「模型说话 → 我执行 → 再问」，防止死循环


# ═══════════════════════════════════════════════
# 1. 工具的「说明书」：参数长什么样
# ═══════════════════════════════════════════════
class ReimburseLimitArgs(BaseModel):
    category: Literal["差旅", "办公", "其他"] = Field(description="费用类别")


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "query_reimburse_limit",
            # description 是模型判断「什么时候该调这个工具」的唯一依据，写含糊它就乱调或不调
            "description": "查询某类费用的单月报销额度上限。用户问某类费用能报多少钱时使用。",
            "parameters": ReimburseLimitArgs.model_json_schema(),
        },
    }
]


# ═══════════════════════════════════════════════
# 2. 工具的真正实现（假数据，重点是协议不是业务）
# ═══════════════════════════════════════════════
LIMITS = {"差旅": 3000, "办公": 500, "其他": 200}


def query_reimburse_limit(category: str) -> dict:
    if category not in LIMITS:
        # 注意：返回错误信息，而不是抛异常。
        # 错误信息会进模型上下文，让它有机会自己改参数重试。
        return {"error": f"未知类别 {category}，只能是 差旅/办公/其他"}
    return {"category": category, "limit": LIMITS[category], "unit": "元/月"}


# 工具注册表：名字 → 函数。以后加工具只需要在这里加一行
TOOL_IMPL = {"query_reimburse_limit": query_reimburse_limit}


def format_errors(exc: ValidationError) -> str:
    return "；".join(
        f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in exc.errors()
    )


# ═══════════════════════════════════════════════
# 3. 执行一个 tool_call：解析 → 校验 → 执行
# ═══════════════════════════════════════════════
def execute_tool_call(slot: dict) -> dict:
    name = slot["name"]
    raw_args = slot["arguments"]

    print(f"    [模型请求] {name}")
    print(f"    [原始参数] {raw_args}")
    print(f"    [参数类型] {type(raw_args).__name__}  ← 是字符串，必须 json.loads")

    try:
        args = json.loads(raw_args)
    except json.JSONDecodeError as e:
        return {"error": f"参数不是合法 JSON：{e}"}
    print(f"    [解析结果] {args}")

    # 关键一步：模型给的参数不可信。schema 里写了枚举，它照样能给"交通"
    try:
        parsed = ReimburseLimitArgs.model_validate(args)
    except ValidationError as e:
        detail = format_errors(e)
        print(f"    [校验失败] {detail}")
        return {"error": f"参数不合法：{detail}。请用 差旅/办公/其他 之一重新调用"}

    print(f"    [校验通过] {parsed}")

    impl = TOOL_IMPL.get(name)
    if impl is None:
        return {"error": f"没有名为 {name} 的工具"}

    result = impl(**parsed.model_dump())
    print(f"    [执行结果] {result}")
    return result


# ═══════════════════════════════════════════════
# 4. 主循环
# ═══════════════════════════════════════════════
def handle_turn(client, messages):
    print("=" * 62)

    total_prompt = 0

    for rnd in range(1, MAX_ROUNDS + 1):
        try:
            stream = client.chat.completions.create(
                model=MODEL,
                messages=messages,
                tools=TOOLS,
                temperature=0,
                stream=True,
                stream_options={"include_usage": True},  # 不加这个，usage 游远是 None
            )
        except OpenAIError as e:
            print(f"\n  [第 {rnd} 轮调用失败] {type(e).__name__}: {str(e)[:100]}")
            return None
        content_part = []
        tool_acc = {}
        usage = None

        for chunk in stream:
            if chunk.usage:
                usage = chunk.usage
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta.content:
                print(delta.content, end="", flush=True)
                content_part.append(delta.content)

            if delta.tool_calls:
                for tcd in delta.tool_calls:
                    slot = tool_acc.setdefault(
                        tcd.index, {"id": "", "name": "", "arguments": ""}
                     )
                    if tcd.id:
                        slot["id"] = tcd.id
                    if tcd.function:
                        if tcd.function.name:
                            slot["name"] = tcd.function.name
                        if tcd.function.arguments:
                            slot["arguments"] += tcd.function.arguments
        text = "".join(content_part)
        if usage:
            total_prompt += usage.prompt_tokens
        if not tool_acc:
            messages.append({"role": "assistant", "content": text})
            print(f"\n [累计 prompt_tokens = {total_prompt}]")
            return text 
        if text:
            print() 
        messages.append(
            {
                "role": "assistant",
                "content": text or None,
                "tool_calls": [
                    {
                        "id": s["id"],
                        "type": "function",
                        "function": {
                            "name": s["name"],
                            "arguments": s["arguments"],
                        },
                    }
                    for s in tool_acc.values()
                ],
            }
        )   
        for s in tool_acc.values():
            result = execute_tool_call(s)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": s["id"],
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )
            print() 
    print(f"  跑满 {MAX_ROUNDS} 轮还没结束，放弃")
    return None 

def main():
    if not API_KEY:
        raise SystemExit("没读到 DEEPSEEK_API_KEY，检查 .env")

    client = OpenAI(api_key=API_KEY, base_url=BASE_URL, timeout=60, max_retries=2)
    messages = [
        {
            "role": "system",
            "content": (
                "你是报销额度查询助手。用户询问某类费用的报销额度时，"
                "必须调用 query_reimburse_limit 工具，不要反问用户。"
            ),
        },
    ]
    while True:
        try:
            question = input("用户：").strip()  # ← 去掉首尾空格
            if not question:
                continue
        except (EOFError, KeyboardInterrupt):
            break

        if question.lower() in {"q", "quit", "exit"}:
            break
        messages.append({"role": "user", "content": question})

        answer = handle_turn(client, messages)

        if answer is None:
            print("模型调用失败")
            messages.pop()


if __name__ == "__main__":
    main()
