"""从源码启动饭点桌面应用。"""

import argparse
from pathlib import Path

from meal_app.app import run


def main():
    parser = argparse.ArgumentParser(description="饭点·校园外卖点餐与配送系统")
    parser.add_argument(
        "--database",
        type=Path,
        default=Path(__file__).resolve().parent / "data" / "meal.sqlite3",
        help="SQLite 数据文件路径，首次运行时初始化",
    )
    run(parser.parse_args().database)


if __name__ == "__main__":
    main()
