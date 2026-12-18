"""Show the configured external login identity without revealing secrets."""
from __future__ import annotations

import argparse
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "config", "external_login_accounts.json")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("provider", choices=("qiyu", "udesk", "all"), default="all")
    args = parser.parse_args()

    with open(CONFIG, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    accounts = data.get("accounts") or {}
    selected = accounts if args.provider == "all" else {args.provider: accounts[args.provider]}
    print(json.dumps({
        "updated_at": data.get("updated_at"),
        "policy": data.get("policy"),
        "accounts": selected,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
