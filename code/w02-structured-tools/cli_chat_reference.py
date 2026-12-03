r"""这是参考实现，不是交付物

跑法：
    cd code\w02-structured-tools
    ..\.venv\Scripts\python.exe cli_chat.py

和 tool_call.py 的区别：
    tool_call.py  问一句就结束，每次重建 messages，非流式
    cli_chat.py   while 循环连续对话，messages 在 main 里创建、跨轮累积，流式输出

流式和工具调用会打架，这个文件解决了三件事：
    1. 流式下 tool_calls 是分片到达的：id 和 name 只在第 1 片有值，
       arguments 被切成很多片，必须按 index 累积、用 += 拼接
    2. 流式下没有现成的消息对象，必须手工拼 assistant 消息的 dict
       （content 用 None 不是 ""，tool_calls 每项都要带 type: "function"）
    3. 模型可能"先说半句再调工具"，所以 content 有值不代表这一轮结束，
       要看这一轮收完之后 tool_acc 是不是空的

跑起来按顺序测：
    1. 差旅能报多少        → 调工具，答案逐字出现
    2. 那办公呢            → 再调一次
    3. 我刚才问的是哪两类  → 能答出"差旅和办公"（验证多轮记忆）
    4. 你好                → 不调工具，直接流式回答
    5. q                   → 退出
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
MAX_ROUNDS = 3


# ═══════════════════════════════════════════════
# 1. 工具的「说明书」
# ═══════════════════════════════════════════════
class ReimburseLimitArgs(BaseModel):
    category: Literal["差旅", "办公", "其他"] = Field(description="费用类别")


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "query_reimburse_limit",
            "description": "查询某类费用的单月报销额度上限。用户问某类费用能报多少钱时使用。",
            "parameters": ReimburseLimitArgs.model_json_schema(),
        },
    }
]


# ═══════════════════════════════════════════════
# 2. 工具的实现
# ═══════════════════════════════════════════════
LIMITS = {"差旅": 3000, "办公": 500, "其他": 200}


def query_reimburse_limit(category: str) -> dict:
    if category not in LIMITS:
        # 返回错误而不是抛异常：错误会进模型上下文，让它有机会改参数重试
        return {"error": f"未知类别 {category}，只能是 差旅/办公/其他"}
    return {"category": category, "limit": LIMITS[category], "unit": "元/月"}


TOOL_IMPL = {"query_reimburse_limit": query_reimburse_limit}


def format_errors(exc: ValidationError) -> str:
    return "；".join(
        f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in exc.errors()
    )


# ═══════════════════════════════════════════════
# 3. 执行工具：解析 → 校验 → 执行
# ═══════════════════════════════════════════════
def execute_tool_call(slot: dict) -> dict:
    """slot 是流式拼出来的 {id, name, arguments}。

    和非流式的区别：那边收的是对象（tc.function.name），这边是字典。
    参数形状变了，取法就得变——这是改造时最容易漏的地方。
    """
    name = slot["name"]
    raw_args = slot["arguments"]
    print(f"  [工具] {name}  参数={raw_args}")

    try:
        args = json.loads(raw_args)
    except json.JSONDecodeError as e:
        return {"error": f"参数不是合法 JSON：{e}"}

    try:
        parsed = ReimburseLimitArgs.model_validate(args)
    except ValidationError as e:
        detail = format_errors(e)
        print(f"  [校验失败] {detail}")
        return {"error": f"参数不合法：{detail}。请用 差旅/办公/其他 之一重新调用"}

    impl = TOOL_IMPL.get(name)
    if impl is None:
        return {"error": f"没有名为 {name} 的工具"}

    result = impl(**parsed.model_dump())
    print(f"  [结果] {result}")
    return result


# ═══════════════════════════════════════════════
# 4. 流式跑一轮
# ═══════════════════════════════════════════════
def handle_turn(client, messages):
    """跑完一轮对话：可能只回答，也可能调几次工具后回答。返回最终文本。"""
    total_prompt = 0

    for rnd in range(1, MAX_ROUNDS + 1):
        try:
            stream = client.chat.completions.create(
                model=MODEL,
                messages=messages,
                tools=TOOLS,
                temperature=0,
                stream=True,
                stream_options={"include_usage": True},  # 不加这个拿不到 usage
            )
        except OpenAIError as e:
            print(f"\n  [第 {rnd} 轮调用失败] {type(e).__name__}: {str(e)[:100]}")
            return None

        content_parts = []      # 攒文本
        tool_acc = {}           # index -> {"id", "name", "arguments"}
        usage = None

        for chunk in stream:
            if chunk.usage:
                usage = chunk.usage
            if not chunk.choices:
                continue

            delta = chunk.choices[0].delta

            # 文本：边收边打，这才是流式的意义
            if delta.content:
                print(delta.content, end="", flush=True)
                content_parts.append(delta.content)

            # 工具调用：分片到达，按 index 累积
            if delta.tool_calls:
                for tcd in delta.tool_calls:
                    slot = tool_acc.setdefault(
                        tcd.index, {"id": "", "name": "", "arguments": ""}
                    )
                    if tcd.id:              # 只有第 1 片有值，后面的都是 None
                        slot["id"] = tcd.id
                    if tcd.function:
                        if tcd.function.name:       # 同样只有第 1 片有值
                            slot["name"] = tcd.function.name
                        if tcd.function.arguments:  # 逐片追加，必须 +=
                            slot["arguments"] += tcd.function.arguments

        text = "".join(content_parts)
        if usage:
            total_prompt += usage.prompt_tokens

        # ---------- 没有工具调用 → 这一轮就是最终回答 ----------
        if not tool_acc:
            messages.append({"role": "assistant", "content": text})
            print(f"\n  [累计 prompt_tokens = {total_prompt}]")
            return text

        # ---------- 有工具调用 → 手工拼 assistant 消息 ----------
        if text:
            print()  # 模型说了半句，先换行，免得工具日志粘在后面

        messages.append(
            {
                "role": "assistant",
                "content": text or None,  # 注意是 None，不是 ""
                "tool_calls": [
                    {
                        "id": s["id"],
                        "type": "function",  # 少了这个，下一轮 400
                        "function": {"name": s["name"], "arguments": s["arguments"]},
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

    print(f"\n  [超过 {MAX_ROUNDS} 轮还没结束，放弃]")
    return None


# ═══════════════════════════════════════════════
# 5. 主循环
# ═══════════════════════════════════════════════
def main():
    if not API_KEY:
        raise SystemExit("没读到 DEEPSEEK_API_KEY，检查 code/.env")

    client = OpenAI(api_key=API_KEY, base_url=BASE_URL, timeout=60, max_retries=0)

    # messages 在这里创建：谁活得更久，谁持有状态
    messages = [
        {
            "role": "system",
            "content": (
                "你是报销额度查询助手。用户询问某类费用的报销额度时，"
                "必须调用 query_reimburse_limit 工具，不要反问用户。"
            ),
        },
    ]

    print("报销助手已就绪，q 退出。")

    while True:
        try:
            question = input("\n你：").strip()
        except (EOFError, KeyboardInterrupt):
            break

        if question.lower() in {"q", "quit", "exit"}:
            break
        if not question:
            continue

        messages.append({"role": "user", "content": question})
        answer = handle_turn(client, messages)

        if answer is None:
            print("  [本轮失败，请重试]")
        # 注意：不在这里 print(answer)——流式过程中已经逐字打出来了


if __name__ == "__main__":
    main()
