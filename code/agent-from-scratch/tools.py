import datetime
import zoneinfo
from typing import Literal, cast

from openai.types.chat import ChatCompletionToolParam
from pydantic import BaseModel, Field


class GetTimeArgs(BaseModel):
    timezone: Literal["Asia/Shanghai", "UTC", "America/New_York"] = Field(default="Asia/Shanghai",
        description="默认用上海时区"
    )


def get_time(timezone: str) -> dict:
    """获取当前时间"""
    tz = zoneinfo.ZoneInfo(timezone)
    now = datetime.datetime.now(tz)
    result = {}
    result["timezone"] = timezone
    result["iso"] = now.isoformat()
    result["human"] = now.strftime("%Y-%m-%d %H:%M:%S")
    result["weekday"] = ["星期一","星期二","星期三","星期四","星期五","星期六","星期日"][now.weekday()]
    return result


# cast 只是给类型检查器看的，运行时什么都不做。
# 为什么需要：TOOLS 是普通 dict 字面量，而 SDK 的 create(tools=...) 要的是
# ChatCompletionToolParam（TypedDict）。运行时两者等价，静态检查器却会报
# "dict 不能赋给 TypedDict"。用 cast 明确告诉检查器"按这个类型看"，
# 比 # type: ignore 好：ignore 是让所有报错闭嘴，cast 是指定一个类型。
TOOLS = cast(
    list[ChatCompletionToolParam],
    [
        {
            "type": "function",
            "function": {
                "name": "get_time",
                # description 是模型判断「什么时候该调这个工具」的唯一依据，写含糊它就乱调或不调
                "description": "获取当前时间。用户问现在几点、今天几号、今天星期几、或者需要知道当前日期时使用。",
                "parameters": GetTimeArgs.model_json_schema(),
            },
        },
    ],
)

TOOLS_IMPL = {"get_time": get_time}




