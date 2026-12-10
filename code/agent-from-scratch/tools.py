import datetime
import zoneinfo
from typing import Literal, cast

from openai.types.chat import ChatCompletionToolParam
from pydantic import BaseModel, Field
from seed_db import DB_PATH, SCHEMA, ROWS
import sqlite3
from pathlib import Path

"""获取当前时间的参数"""


class GetTimeArgs(BaseModel):
    timezone: Literal["Asia/Shanghai", "UTC", "America/New_York"] = Field(
        default="Asia/Shanghai", description="默认用上海时区"
    )


"""查询 SQL 数据库的参数"""


class QuerySQLArgs(BaseModel):
    sql: str = Field(description="只接受 SELECT 查询语句，用于统计和检索报销记录")


"""读取文件"""


class ReadFileArgs(BaseModel):
    path: str = Field(description="相对项目目录的文件路径，例如 README.md")


MAX_ROWS = 100


def query_sqlite(sql: str) -> dict:
    """查询 SQLite 数据库"""
    result = {}
    try:
        uri = DB_PATH.as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5)
    except sqlite3.Error as e:
        print(f"error:打开数据库失败", e)
        result = {"error": f"打开数据库失败：{e}"}

    try:
        cur = conn.execute(sql)
        columns = [col[0] for col in cur.description] if cur.description else []
        rows = cur.fetchall()
        truncated = len(rows) > MAX_ROWS

        rows_count = len(rows)
        result = {
            "columns": columns,
            "rows": [list(r) for r in rows[:MAX_ROWS]],
            "row_count": rows_count,
            "truncated": truncated,
        }
    except sqlite3.Error as e:
        print(f"error:查询数据库失败", e)
        result = {"error": f"查询数据库失败：{e}"}
    finally:
        conn.close()
    return result


"""获取当前时间的返回值"""


def get_time(timezone: str) -> dict:
    """获取当前时间"""
    tz = zoneinfo.ZoneInfo(timezone)
    now = datetime.datetime.now(tz)
    result = {}
    result["timezone"] = timezone
    result["iso"] = now.isoformat()
    result["human"] = now.strftime("%Y-%m-%d %H:%M:%S")
    result["weekday"] = [
        "星期一",
        "星期二",
        "星期三",
        "星期四",
        "星期五",
        "星期六",
        "星期日",
    ][now.weekday()]
    return result


BASE = Path(__file__).resolve().parent
MAX_LINES = 200
def read_file(path: str) -> dict:
    """读一个文本文件。只允许读项目目录内的文件。"""
    target = (BASE / path).resolve()
    if not target.is_relative_to(BASE):
        return {"error": f"文件路径超出项目目录：{path}"}
    if not target.is_file():
        return {"error": f"不是一个可读的文件：{path}"}
    result = {}
    content = ""
    lines = 0
    truncated = False
    try:
        with open(target, "r", encoding="utf-8") as f:
            for line in f:
                if lines > MAX_LINES:
                    truncated = True
                    break
                content += line
                lines += 1
            result = {
                "path": path,
                "content": content,
                "lines": lines,
                "truncated": truncated,
            }
    except (OSError, UnicodeDecodeError) as e:
        result = {"error": f"读取失败：这不是文本文件，或者编码不是 UTF-8：{e}"}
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
        {
            "type": "function",
            "function": {
                "name": "query_sqlite",
                "description": "查询 SQLite 数据库。用户需要统计和检索报销记录时使用。",
                "parameters": QuerySQLArgs.model_json_schema(),
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_file",
                "description": "读取文本文件。用户需要查看文件内容时使用。",
                "parameters": ReadFileArgs.model_json_schema(),
            },
        }
    ],
)

TOOLS_IMPL = {
    "get_time": (get_time, GetTimeArgs),
    "query_sqlite": (query_sqlite, QuerySQLArgs),
    "read_file": (read_file, ReadFileArgs),
}
