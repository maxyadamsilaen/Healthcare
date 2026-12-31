import json
import os
import shutil
import socket
import subprocess
import sys
import urllib.request

print(
    sys.version,
    "free GiB",
    shutil.disk_usage(".").free // 2**30,
    "cores",
    os.cpu_count(),
)
for cmd in (
    "docker compose version",
    "docker version --format {{.Server.Version}}",
    ".tools/dbmate --version",
    ".tools/bin/uv --version",
):
    if shutil.which(cmd.split()[0]):
        subprocess.run(cmd.split())
for p in [8000, 8111, 55432, 55433, 11434]:
    with socket.socket() as s:
        print(p, "occupied" if not s.connect_ex(("127.0.0.1", p)) else "available")
try:
    request = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    names = [
        m["name"]
        for m in json.load(request.open("http://127.0.0.1:11434/api/tags", timeout=4))[
            "models"
        ]
    ]
except OSError:
    names = []
print("Ollama", names)
if "ollama" in sys.argv or "fast" in sys.argv:
    import yaml

    for t in yaml.safe_load(open("config/models.ollama.yaml"))["targets"]:
        if "fast" in sys.argv and t["id"] != "small":
            continue
        name = t["model"]
        if name not in names or "cloud" in name.lower():
            sys.exit("Missing local " + name)
        info = json.load(
            request.open(
                "http://127.0.0.1:11434/api/show",
                json.dumps({"model": name}).encode(),
                timeout=10,
            )
        )
        if info.get("remote_host") or "completion" not in info.get("capabilities", []):
            sys.exit("Incompatible " + name)
