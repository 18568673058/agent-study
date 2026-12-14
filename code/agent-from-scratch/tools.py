import datetime
import sqlite3
import time
import zoneinfo
from pathlib import Path
from typing import Literal, cast

from openai.types.chat import ChatCompletionToolParam
from pydantic import BaseModel, Field

from seed_db import DB_PATH

# ── 参数模型：每个工具一份 ──────────────────────────


class GetTimeArgs(BaseModel):
    timezone: Literal["Asia/Shanghai", "UTC", "America/New_York"] = Field(
        default="Asia/Shanghai", description="默认用上海时区"
    )


class QuerySQLArgs(BaseModel):
    sql: str = Field(description="只接受 SELECT 查询语句，用于统计和检索报销记录")


class ReadFileArgs(BaseModel):
    path: str = Field(description="相对项目目录的文件路径，例如 README.md")


# ── 常量 ──────────────────────────────────────────

QUERY_TIMEOUT = 2.0     # 单次查询的执行时长上限（秒）
CONNECT_TIMEOUT = 5.0   # 等数据库锁的时长上限（秒），和查询超时不是一回事
MAX_ROWS = 100          # 一次查询最多返回多少行
MAX_LINES = 200         # 一次读文件最多返回多少行

BASE = Path(__file__).resolve().parent


# ── 工具实现 ──────────────────────────────────────


def query_sqlite(sql: str, timeout: float = QUERY_TIMEOUT) -> dict:
    """只读查询 expenses 库，带执行超时。

    为什么用 set_progress_handler：
        SQLite 没有"查询超时"这个参数，conn.close() 也打断不了正在执行的语句。
        唯一能在执行中途插手的位置是 progress handler —— SQLite 每执行 N 条
        虚拟机指令就回调一次，回调返回非 0 立即中止，抛 OperationalError。
    """
    # 用 monotonic 算截止时间：它单调递增，不会被系统改时间影响
    deadline = time.monotonic() + timeout

    def _guard() -> int:
        return 1 if time.monotonic() > deadline else 0

    try:
        uri = DB_PATH.as_uri() + "?mode=ro"     # 只读连接，写操作在连接层就被拒
        conn = sqlite3.connect(uri, uri=True, timeout=CONNECT_TIMEOUT)
    except sqlite3.Error as e:
        # 连接失败必须当场返回：否则后面 conn 未定义，或在 None 上调方法
        code = "locked" if "locked" in str(e) else "connect_failed"
        return {"error": f"打开数据库失败：{e}", "code": code}

    try:
        conn.set_progress_handler(_guard, 1000)   # 每 1000 条指令检查一次超时
        cur = conn.execute(sql)
        columns = [col[0] for col in cur.description] if cur.description else []
        rows = cur.fetchall()
        return {
            "columns": columns,
            "rows": [list(r) for r in rows[:MAX_ROWS]],
            "row_count": len(rows),
            "truncated": len(rows) > MAX_ROWS,
        }
    except sqlite3.OperationalError as e:
        # 必须放在 sqlite3.Error 之前：OperationalError 是它的子类
        if "interrupted" in str(e):
            # timeout：同样的输入再跑一次还是超时，重试没意义
            return {
                "error": (
                    f"查询超时（超过 {timeout} 秒）：请缩小范围——"
                    "加 WHERE 条件、减少连表、或用 LIMIT 限制行数"
                ),
                "code": "timeout",
            }
        msg = str(e)
        if "locked" in msg or "busy" in msg:
            # locked：这是"临时状态"，等一会儿锁释放就能成功 → 值得重试
            return {"error": f"数据库正忙：{e}", "code": "locked"}
        # 语法错、表不存在、字段不存在：模型写错了，重试同一串 SQL 也一样
        return {"error": f"SQL 执行失败：{e}", "code": "invalid_sql"}
    except sqlite3.Error as e:
        return {"error": f"SQL 执行失败：{e}", "code": "sql_error"}
    finally:
        conn.close()


def get_time(timezone: str) -> dict:
    """获取当前时间"""
    tz = zoneinfo.ZoneInfo(timezone)
    now = datetime.datetime.now(tz)
    return {
        "timezone": timezone,
        "iso": now.isoformat(),
        "human": now.strftime("%Y-%m-%d %H:%M:%S"),
        "weekday": [
            "星期一",
            "星期二",
            "星期三",
            "星期四",
            "星期五",
            "星期六",
            "星期日",
        ][now.weekday()],
    }


def read_file(path: str) -> dict:
    """读一个文本文件。只允许读项目目录内的文件。"""
    # resolve() 会把 .. 展开成真实路径。不展开的话，下面那个判断能被绕过
    target = (BASE / path).resolve()
    if not target.is_relative_to(BASE):
        return {"error": f"文件路径超出项目目录：{path}", "code": "path_outside"}
    if not target.is_file():
        return {"error": f"不是一个可读的文件：{path}", "code": "not_found"}

    content = ""
    lines = 0
    truncated = False
    try:
        with open(target, "r", encoding="utf-8") as f:
            for line in f:
                if lines >= MAX_LINES:      # 先判后加，正好保留 MAX_LINES 行
                    truncated = True
                    break
                content += line             # 不能 .strip()，否则缩进全丢
                lines += 1
    except UnicodeDecodeError:
        # 二进制文件：换个时候读还是读不了
        return {"error": "读取失败：这不是 UTF-8 文本文件", "code": "not_text"}
    except PermissionError:
        # 文件正被别的程序写（Windows 很常见）：等一会儿就好了 → 值得重试
        return {"error": f"读取失败：文件被占用或无权限：{path}", "code": "locked"}
    except OSError as e:
        return {"error": f"读取失败：{e}", "code": "io_error"}

    return {
        "path": path,
        "content": content,
        "lines": lines,
        "truncated": truncated,
    }


# ── 给模型看的工具清单 ────────────────────────────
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
        },
    ],
)

# name -> (实现函数, 参数模型)。加工具只改这张表，execute_tool_call 不用动
TOOLS_IMPL = {
    "get_time": (get_time, GetTimeArgs,True),
    "query_sqlite": (query_sqlite, QuerySQLArgs,True),
    "read_file": (read_file, ReadFileArgs,True),
}
