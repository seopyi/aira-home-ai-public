"""Manage ARIA's own macOS login service; credentials stay in runtime config."""
from __future__ import annotations

import argparse
import getpass
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
LABEL = "ai.aria.home"


def main() -> int:
    parser = argparse.ArgumentParser(description="ARIA Mac 상시 실행 관리")
    parser.add_argument("action", choices=["plan", "install", "status", "remove", "set-tunnel-token"])
    parser.add_argument("--lan", action="store_true", help="같은 Wi-Fi의 직접 접속도 허용")
    parser.add_argument("--tunnel-token-file", type=Path)
    args = parser.parse_args()
    if args.lan and args.tunnel_token_file:
        parser.error("외부 연결과 --lan을 함께 사용할 수 없어요. 서버는 Mac 내부 주소에서만 실행해요.")
    if sys.platform != "darwin":
        parser.error("이 도구는 macOS용이에요.")
    python = ROOT / ".venv/bin/python"
    agent = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
    logs = Path.home() / "Library/Logs/ARIA"
    if args.action == "set-tunnel-token":
        token = getpass.getpass("Cloudflare Tunnel 토큰 (화면에 표시되지 않아요): ").strip()
        if not token:
            parser.error("토큰이 비어 있어요.")
        token_file = Path.home() / ".config/aria/tunnel-token"
        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.parent.chmod(0o700)
        descriptor = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w") as target:
            target.write(token)
        token_file.chmod(0o600)
        print("Tunnel 토큰을 개인 설정 폴더에 저장했어요. 저장소나 로그에는 넣지 않아요.")
        return 0
    domain = f"gui/{os.getuid()}"
    command = [str(python), "-u", str(ROOT / "tools/run_local.py"), "--no-browser", "--keep-awake"]
    if args.lan:
        command.append("--lan")
    if args.tunnel_token_file:
        token_file = args.tunnel_token_file.expanduser().resolve()
        if not token_file.is_file():
            parser.error("Tunnel 토큰 파일을 먼저 저장해 주세요.")
        command += ["--tunnel-token-file", str(token_file)]
    plan = {
        "Label": LABEL, "ProgramArguments": command, "WorkingDirectory": str(ROOT),
        "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 15, "ExitTimeOut": 20,
        "StandardOutPath": str(logs / "home.log"), "StandardErrorPath": str(logs / "home-error.log"),
    }
    if args.action == "plan":
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0
    if args.action == "status":
        return subprocess.run(["launchctl", "print", f"{domain}/{LABEL}"]).returncode
    if agent.exists():
        previous = plistlib.loads(agent.read_bytes())
        if previous.get("Label") != LABEL or previous.get("WorkingDirectory") != str(ROOT):
            parser.error("다른 작업 폴더의 상시 실행 설정을 보존했어요. 기존 설정을 먼저 확인해 주세요.")
    if args.action == "remove":
        subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], capture_output=True)
        agent.unlink(missing_ok=True)
        print("ARIA 자동 실행을 해제했어요. DB는 그대로 유지돼요.")
        return 0
    if not python.exists():
        parser.error(".venv를 먼저 설치해 주세요.")
    logs.mkdir(parents=True, exist_ok=True)
    agent.parent.mkdir(parents=True, exist_ok=True)
    agent.write_bytes(plistlib.dumps(plan))
    agent.chmod(0o600)
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], capture_output=True)
    # bootout returns before launchd has fully unloaded an active job.
    # Wait for that job to disappear before registering its replacement.
    deadline = time.monotonic() + 20
    while subprocess.run(["launchctl", "print", f"{domain}/{LABEL}"], capture_output=True).returncode == 0:
        if time.monotonic() >= deadline:
            raise RuntimeError("기존 ARIA 서비스 종료를 기다리는 중이에요. 잠시 후 설치를 다시 실행해 주세요.")
        time.sleep(0.25)
    subprocess.run(["launchctl", "bootstrap", domain, str(agent)], check=True)
    print("ARIA 로그인 자동 시작과 종료 후 재시작을 설정했어요. 실행 중에는 자동 잠자기를 막아요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
