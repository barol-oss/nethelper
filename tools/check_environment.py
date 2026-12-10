"""Read-only Ubuntu/service preflight. Never prints the API key."""

import argparse
import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import requests


def main():
    parser = argparse.ArgumentParser(description="NetHelper 环境与服务检查（只读）")
    parser.add_argument("--backend", default="http://127.0.0.1:8001")
    parser.add_argument("--services-only", action="store_true", help="从 Windows 检查虚拟机后端时使用")
    args = parser.parse_args()
    checks = {}
    if not args.services_only:
        checks["linux"] = {"ok": platform.system() == "Linux", "platform": platform.system()}
        for name, binary in (("mininet", "mn"), ("ovs", "ovs-vsctl"), ("ryu", "ryu-manager")):
            if not shutil.which(binary):
                checks[name] = {"ok": False, "error": f"未找到 {binary}"}
                continue
            try:
                result = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=8)
                checks[name] = {"ok": result.returncode == 0,
                                "version": (result.stdout or result.stderr).strip()[:500]}
            except (OSError, subprocess.SubprocessError) as exc:
                checks[name] = {"ok": False, "error": str(exc)}
    try:
        response = requests.get(args.backend.rstrip("/") + "/api/health/details", timeout=8)
        response.raise_for_status()
        checks["services"] = response.json()
    except (requests.RequestException, ValueError) as exc:
        checks["services"] = {"ok": False, "error": str(exc)}
    print(json.dumps(checks, ensure_ascii=False, indent=2))
    return 0 if all(c.get("ok") for c in checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
