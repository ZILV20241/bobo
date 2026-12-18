"""Create the first administrator account and print its temporary password."""
from __future__ import annotations

import argparse
import os
import sys

PLATFORM_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLATFORM_DIR, "src"))

from bpo.auth import AuthStore  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="创建首个管理员账号")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--display-name", default="管理员")
    parser.add_argument("--channels", default="qiyu,ud")
    args = parser.parse_args()

    store = AuthStore()
    username = args.username.strip().lower()
    if any(user["username"] == username for user in store.list_users()):
        raise SystemExit(f"账号已存在：{username}")
    channels = [item.strip() for item in args.channels.split(",") if item.strip()]
    user, password = store.create_user(
        username,
        args.display_name,
        "admin",
        channels,
    )
    print(f"已创建管理员：{user['username']}（{user['display_name']}）")
    print(f"临时密码：{password}")
    print("首次登录后会要求修改密码。请勿把密码提交到仓库。")


if __name__ == "__main__":
    main()
