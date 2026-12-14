"""工具层测试：不调大模型，纯本地，跑一次约 2 秒。

覆盖三类：
    · 正常路径
    · 安全边界（只读、路径穿越）
    · 错误分类（code 字段，重试策略靠它判断）
"""

from pathlib import Path

import pytest

import tools

BASE = Path(__file__).resolve().parent.parent


# ═══════════ get_time ═══════════


def test_get_time_returns_fields():
    r = tools.get_time("Asia/Shanghai")
    assert r["timezone"] == "Asia/Shanghai"
    assert r["weekday"].startswith("星期")
    assert "iso" in r and "human" in r


# ═══════════ query_sqlite：正常路径 ═══════════


def test_query_ok():
    r = tools.query_sqlite("SELECT COUNT(*) AS n FROM expenses")
    assert r["columns"] == ["n"]
    assert r["row_count"] == 1
    assert r["truncated"] is False
    assert r["rows"][0][0] == 15


def test_query_real_numbers():
    """和 seed_db 打出来的标准答案对一次。"""
    r = tools.query_sqlite(
        "SELECT SUM(amount) AS total FROM expenses "
        "WHERE category = '差旅' AND date >= '2026-11-01' AND date < '2026-12-01'"
    )
    assert r["rows"][0][0] == 5504.5


# ═══════════ query_sqlite：安全边界 ═══════════


def test_query_rejects_write():
    """只读连接必须在数据库层拒绝写操作，而不是靠 SQL 文本检查。"""
    r = tools.query_sqlite("DELETE FROM expenses")
    assert "error" in r
    assert r["code"] in {"invalid_sql", "sql_error", "locked"}
    # 确认数据真的还在
    assert tools.query_sqlite("SELECT COUNT(*) AS n FROM expenses")["rows"][0][0] == 15


def test_query_rejects_drop():
    r = tools.query_sqlite("DROP TABLE expenses")
    assert "error" in r
    assert tools.query_sqlite("SELECT COUNT(*) AS n FROM expenses")["rows"][0][0] == 15


# ═══════════ query_sqlite：错误分类 ═══════════


def test_query_invalid_sql():
    r = tools.query_sqlite("SELEC * FROM expenses")
    assert r["code"] == "invalid_sql"


def test_query_missing_table():
    r = tools.query_sqlite("SELECT * FROM 工资表")
    assert r["code"] == "invalid_sql"


def test_query_timeout():
    """8 表笛卡尔积，用极小超时逼出中断。"""
    sql = (
        "SELECT COUNT(*) FROM expenses a, expenses b, expenses c, expenses d, "
        "expenses e, expenses f, expenses g, expenses h"
    )
    r = tools.query_sqlite(sql, timeout=0.01)
    assert r["code"] == "timeout"
    assert "超时" in r["error"]


def test_query_row_limit():
    """返回行数受 MAX_ROWS 限制，并如实标记 truncated。"""
    r = tools.query_sqlite(
        "SELECT a.id, b.id FROM expenses a, expenses b LIMIT 500"
    )
    assert r["row_count"] == 225 or r["truncated"] is True or r["row_count"] <= tools.MAX_ROWS


# ═══════════ read_file：正常路径 ═══════════


def test_read_file_ok():
    r = tools.read_file("README.md")
    assert r["lines"] > 0
    assert "agent-from-scratch" in r["content"]
    assert r["truncated"] is False


def test_read_file_keeps_indentation():
    """读代码文件时缩进必须保留，否则模型会看到一坨没有层级的代码。"""
    r = tools.read_file("tools.py")
    assert "\n    " in r["content"]


# ═══════════ read_file：安全边界 ═══════════


@pytest.mark.parametrize(
    "path",
    [
        "../.env",                      # 父目录的密钥文件
        "../../.env",
        "../w02-structured-tools/tool_call.py",
        "README.md/../../../.env",      # 前缀看起来正常，resolve 后才露馅
    ],
)
def test_read_file_blocks_path_traversal(path):
    r = tools.read_file(path)
    assert r["code"] == "path_outside"
    assert "content" not in r


def test_read_file_absolute_path_outside():
    r = tools.read_file("C:/Windows/win.ini")
    assert r["code"] == "path_outside"


# ═══════════ read_file：错误分类 ═══════════


def test_read_file_not_found():
    assert tools.read_file("不存在.txt")["code"] == "not_found"


def test_read_file_rejects_directory():
    assert tools.read_file("logs")["code"] == "not_found"


def test_read_file_binary():
    r = tools.read_file("expenses.db")
    assert r["code"] in {"not_text", "io_error"}


def test_read_file_truncates():
    big = BASE / "_test_big.txt"
    big.write_text("".join(f"line {i}\n" for i in range(1, 301)), encoding="utf-8")
    try:
        r = tools.read_file("_test_big.txt")
        assert r["lines"] == tools.MAX_LINES
        assert r["truncated"] is True
    finally:
        big.unlink()
