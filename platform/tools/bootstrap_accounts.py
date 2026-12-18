"""Build the hashed account seed and one-time credential sheet from Excel."""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys

from openpyxl import load_workbook

PLATFORM_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLATFORM_DIR, "src"))

from bpo.auth import generate_temporary_password, hash_password  # noqa: E402


NAME_TO_USERNAME: dict[str, str] = {}


def channels_from_platform(value: str) -> list[str]:
    text = str(value or "").lower()
    channels = []
    if "ud" in text:
        channels.append("ud")
    if "七鱼" in text or "qiyu" in text:
        channels.append("qiyu")
    return channels


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--source",
        default=os.path.join(os.getcwd(), "接待渠道-权限表.xlsx"),
    )
    parser.add_argument(
        "--seed",
        default=os.path.join(PLATFORM_DIR, "config", "accounts.seed.json"),
    )
    parser.add_argument(
        "--credentials",
        required=True,
        help="One-time plaintext credential CSV output. Delete after distribution.",
    )
    args = parser.parse_args()

    workbook = load_workbook(args.source, read_only=True, data_only=True)
    sheet = workbook.worksheets[0]
    headers = [
        str(cell.value or "").strip()
        for cell in next(sheet.iter_rows(min_row=1, max_row=1))
    ]
    expected = ["序列", "姓名", "接待渠道", "接待平台", "权限"]
    if headers[:5] != expected:
        raise ValueError(f"Unexpected headers: {headers}")

    users = []
    credentials = []
    for row in sheet.iter_rows(min_row=2, values_only=True):
        sequence, display_name, channel_label, platform, role_label = row[:5]
        display_name = str(display_name or "").strip()
        if not display_name:
            continue
        username = NAME_TO_USERNAME.get(
            display_name,
            f"user{int(sequence):02d}" if sequence else f"user{len(users) + 1:02d}",
        )
        temporary_password = generate_temporary_password()
        role = "admin" if "管理" in str(role_label or "") else "agent"
        channels = channels_from_platform(platform)
        users.append(
            {
                "username": username,
                "display_name": display_name,
                "role": role,
                "channels": channels,
                "must_change_password": True,
                "password_hash": hash_password(temporary_password),
            }
        )
        credentials.append(
            [
                username,
                display_name,
                role,
                "/".join(channels),
                str(channel_label or ""),
                str(platform or ""),
                temporary_password,
            ]
        )
    workbook.close()

    os.makedirs(os.path.dirname(args.seed), exist_ok=True)
    with open(args.seed, "w", encoding="utf-8") as handle:
        json.dump(
            {
                "source": os.path.basename(args.source),
                "users": users,
            },
            handle,
            ensure_ascii=False,
            indent=2,
        )

    os.makedirs(os.path.dirname(args.credentials), exist_ok=True)
    with open(args.credentials, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["账号", "姓名", "角色", "接待平台", "接待渠道", "原平台", "初始密码"]
        )
        writer.writerows(credentials)

    print(
        json.dumps(
            {
                "users": len(users),
                "seed": args.seed,
                "credentials": args.credentials,
            },
            ensure_ascii=True,
        )
    )


if __name__ == "__main__":
    main()
