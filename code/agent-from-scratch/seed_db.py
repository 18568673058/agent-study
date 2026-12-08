r"""造测试数据：expenses.db。

跑法：
    cd code\agent-from-scratch
    ..\.venv\Scripts\python.exe seed_db.py

每次运行都会重建数据库（先删文件再建），可以反复跑，结果一样。

数据设计（这几条是刻意的）：
    · 15 条记录，只覆盖 2026 年 10 月和 11 月。
      今天是 12 月，"上个月" = 11 月，问法能对上真实场景。
    · 三个类别：差旅 / 办公 / 其他，和 tools.py 里的枚举一致。
    · 金额不是随便写的：各月各类别的合计都是好算的数，
      下面「验证答案」那一节会直接把标准答案打出来。
    · 加了 CHECK 约束（类别只能是那三个、金额必须 > 0），
      万一哪天写操作放开了，脏数据在数据库层就会被挡住。
"""

import sqlite3
from pathlib import Path

# 用 __file__ 定位，不依赖你从哪个目录运行
DB_PATH = Path(__file__).resolve().parent / "expenses.db"

SCHEMA = """
CREATE TABLE expenses (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT    NOT NULL CHECK (category IN ('差旅', '办公', '其他')),
    amount   REAL    NOT NULL CHECK (amount > 0),
    date     TEXT    NOT NULL,
    note     TEXT
);
"""

# (category, amount, date, note)
ROWS = [
    # ---------- 2026 年 10 月 ----------
    ("差旅", 1280.00, "2026-10-08", "高铁往返上海"),
    ("办公", 268.00, "2026-10-12", "A4 纸和墨盒"),
    ("差旅", 86.50, "2026-10-15", "打车去客户处"),
    ("其他", 45.00, "2026-10-20", "快递费"),
    ("差旅", 2150.00, "2026-10-26", "北京出差住宿两晚"),
    # ---------- 2026 年 11 月 ----------
    ("差旅", 960.00, "2026-11-03", "广州出差机票"),
    ("办公", 399.00, "2026-11-06", "键盘和鼠标"),
    ("差旅", 128.00, "2026-11-11", "打车往返机场"),
    ("其他", 78.00, "2026-11-13", "会议室零食"),
    ("差旅", 1880.00, "2026-11-18", "深圳客户拜访住宿"),
    ("办公", 156.00, "2026-11-22", "U 盘和网线"),
    ("差旅", 86.50, "2026-11-25", "打车去客户处"),
    ("其他", 32.00, "2026-11-27", "停车费"),
    ("办公", 640.00, "2026-11-28", "办公椅维修"),
    ("差旅", 2450.00, "2026-11-30", "杭州出差住宿"),
]


def main():
    if DB_PATH.exists():
        DB_PATH.unlink()

    conn = sqlite3.connect(DB_PATH)
    try:
        conn.executescript(SCHEMA)
        conn.executemany(
            "INSERT INTO expenses (category, amount, date, note) VALUES (?, ?, ?, ?)",
            ROWS,
        )
        conn.commit()

        print(f"已写入 {len(ROWS)} 条记录")
        print(f"数据库：{DB_PATH}\n")

        # ---------- 验证答案：Agent 回答后拿这张表对 ----------
        print("各月各类别合计（标准答案）：")
        print(f"{'月份':<10}{'类别':<8}{'金额':>10}")
        print("-" * 28)
        rows = conn.execute(
            """
            SELECT substr(date, 1, 7) AS month, category, SUM(amount)
            FROM expenses
            GROUP BY month, category
            ORDER BY month, category
            """
        ).fetchall()
        for month, category, total in rows:
            print(f"{month:<12}{category:<10}{total:>8.2f}")

        grand = conn.execute("SELECT SUM(amount) FROM expenses").fetchone()[0]
        print("-" * 28)
        print(f"{'合计':<22}{grand:>8.2f}")

        print("\n常用的几个问题 + 预期答案：")
        checks = [
            ("上个月差旅报销一共多少钱", "2026-11 差旅", "5504.50"),
            ("上个月一共报销多少钱", "2026-11 全部", "6809.50"),
            ("差旅和办公哪个花得多", "全部月份差旅", "9021.00 vs 1463.00"),
        ]
        for q, scope, answer in checks:
            print(f"  {q}  →  {scope}：{answer}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
