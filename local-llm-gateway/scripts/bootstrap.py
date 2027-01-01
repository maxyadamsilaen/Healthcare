import os
import secrets
from pathlib import Path

os.umask(0o077)
if not Path(".env").exists():
    with open(".env", "x") as f:
        for line in Path(".env.example").read_text().splitlines():
            name = line.partition("=")[0]
            if name in {
                "CLIENT_A_KEY",
                "CLIENT_B_KEY",
                "DB_PASSWORD",
                "RUNTIME_PASSWORD",
                "TEST_PASSWORD",
                "TEST_RUNTIME",
            }:
                line += secrets.token_hex(24)
            print(line, file=f)
