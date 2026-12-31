import os
import secrets
from pathlib import Path

os.umask(0o077)
if not Path(".env").exists():
    with open(".env", "x") as f:
        for line in Path(".env.example").read_text().splitlines():
            print(line + secrets.token_hex(24), file=f)
Path(".env").chmod(0o600)
