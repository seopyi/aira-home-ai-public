"""Launch one local server and the voice client against the same storage."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
PC = ROOT / "apps" / "pc-assistant"
sys.path.insert(0, str(ROOT))

from aria_core.runtime_config import load_runtime_env
from aria_core.ai_policy import enforce_free_environment


def is_aria_server(url: str) -> bool:
    try:
        with urllib.request.urlopen(url + "/health", timeout=0.5) as response:
            payload = json.load(response)
        return payload.get("ok") is True and payload.get("service") == "aria-server"
    except (OSError, ValueError, urllib.error.URLError):
        return False


def lan_address() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return str(sock.getsockname()[0])
    except OSError:
        return "<Mac의 Wi-Fi IP>"


def main() -> int:
    parser = argparse.ArgumentParser(description="ARIA 중앙 서버와 집 PC 음성 클라이언트 실행")
    parser.add_argument("--no-voice", action="store_true", help="중앙 서버만 실행")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--lan", action="store_true", help="같은 Wi-Fi의 휴대폰 접속 허용")
    parser.add_argument("--keep-awake", action="store_true", help="macOS에서 실행 중 자동 잠자기 방지")
    parser.add_argument("--tunnel-token-file", type=Path, help="Cloudflare Tunnel 토큰 파일 경로")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    tunnel_binary = None
    if args.tunnel_token_file:
        if args.lan:
            parser.error("외부 연결은 Mac 내부 주소에서만 실행해요. --lan과 Tunnel을 함께 사용할 수 없어요.")
        args.tunnel_token_file = args.tunnel_token_file.expanduser().resolve()
        if not args.tunnel_token_file.is_file():
            parser.error("Tunnel 토큰 파일을 찾을 수 없어요.")
        tunnel_binary = shutil.which("cloudflared")
        if not tunnel_binary:
            local_binary = Path.home() / ".local/bin/cloudflared"
            if local_binary.is_file():
                tunnel_binary = str(local_binary)
        if not tunnel_binary:
            parser.error("cloudflared를 먼저 설치해 주세요.")
    load_runtime_env()
    env = os.environ.copy()
    enforce_free_environment(env)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(PC), env.get("PYTHONPATH", "")])
    env["USE_REMOTE_SERVER"] = "true"
    url = f"http://127.0.0.1:{args.port}"
    env["ARIA_SERVER_URL"] = url
    env.setdefault("ARIA_SERVER_TIMEOUT_SEC", "30")
    env.setdefault("USE_LOCAL_STT", "true")
    env.setdefault("USE_LOCAL_TTS", "true")
    if sys.platform == "darwin":
        env.setdefault("FULL_DUPLEX", "true")
    env.setdefault("ARIA_ALLOW_PAID_AI", "false")
    env.setdefault("ARIA_SERVER_RUN_ALARM_WORKER", "true")
    env.setdefault("ARIA_SERVER_ENABLE_WATCHDOG", "true")
    # Server owns scheduling; avoid duplicate local proactive workers.
    env["ENABLE_PROACTIVE_ALERTS"] = "false"
    env["ENABLE_AUTONOMOUS_TRIGGERS"] = "false"
    ollama_binary = shutil.which("ollama")
    bundled_ollama = Path.home() / ".local/share/aria/ollama/ollama"
    if not ollama_binary and bundled_ollama.is_file():
        ollama_binary = str(bundled_ollama)
    if ollama_binary:
        env.setdefault("LOCAL_LLM_CHAT_MODEL", "qwen3.5:4b")
    env["LOCAL_LLM_URL"] = "http://127.0.0.1:11434/v1"
    env["OLLAMA_HOST"] = "127.0.0.1:11434"
    env["OLLAMA_CONTEXT_LENGTH"] = "4096"
    env["OLLAMA_NUM_PARALLEL"] = "1"
    env["OLLAMA_MAX_LOADED_MODELS"] = "1"
    children: list[subprocess.Popen] = []
    server: subprocess.Popen | None = None
    ollama_process: subprocess.Popen | None = None
    sleep_guard: subprocess.Popen | None = None
    tunnel_process: subprocess.Popen | None = None

    def stop(_signum=None, _frame=None):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        if ollama_binary and env.get("LOCAL_LLM_CHAT_MODEL"):
            from aria_core.local_ai import keep_alive, request as local_request
            try:
                local_request("/api/version", timeout=0.5)
            except Exception:
                ollama_process = subprocess.Popen([ollama_binary, "serve"], cwd=ROOT, env=env)
                children.append(ollama_process)
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and ollama_process.poll() is None:
                    try:
                        local_request("/api/version", timeout=0.5)
                        break
                    except Exception:
                        time.sleep(0.2)
            # Warm the downloaded model before opening the microphone. A missing
            # model leaves deterministic commands usable, never a paid fallback.
            try:
                from apps.server.local_language import SYSTEM, SCHEMA
                local_request("/api/chat", {"model": env["LOCAL_LLM_CHAT_MODEL"],
                    "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "준비"}],
                    "format": SCHEMA, "stream": False,
                    "think": False, "keep_alive": keep_alive(), "options": {"num_ctx": 4096, "num_predict": 1}}, timeout=30)
                print(f"무료 로컬 언어 모델 준비: {env['LOCAL_LLM_CHAT_MODEL']}", flush=True)
            except Exception:
                print("로컬 언어 모델을 준비하지 못했어요. 기본 명령은 사용 가능하며 유료 폴백은 차단됩니다.", flush=True)
        if args.keep_awake and sys.platform == "darwin":
            sleep_guard = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
        if not is_aria_server(url):
            server = subprocess.Popen([
                sys.executable, "-m", "uvicorn", "apps.server.main:app",
                "--host", "0.0.0.0" if args.lan else "127.0.0.1",
                "--port", str(args.port),
                "--no-access-log",
                "--no-proxy-headers",
            ], cwd=ROOT, env=env)
            children.append(server)
            deadline = time.monotonic() + 30
            while not is_aria_server(url):
                if server.poll() is not None:
                    print("서버를 시작하지 못했어요. 포트와 위의 오류를 확인해 주세요.", flush=True)
                    return 1
                if time.monotonic() >= deadline:
                    print("서버 시작 시간이 초과됐어요. 위의 오류를 확인해 주세요.", flush=True)
                    return 1
                time.sleep(0.2)
        else:
            if tunnel_binary:
                print("외부 연결 모드에서는 기존 서버를 재사용하지 않아요. 기존 서버를 종료한 뒤 다시 실행해 주세요.", flush=True)
                return 1
            print("실행 중인 ARIA 서버에 연결합니다. 기존 서버는 종료하지 않습니다.", flush=True)
        if tunnel_binary:
            tunnel_process = subprocess.Popen([
                tunnel_binary, "tunnel", "--no-autoupdate", "run",
                "--token-file", str(args.tunnel_token_file),
            ], cwd=ROOT, env=env)
        print(f"\n웹 화면: {url}/web", flush=True)
        if args.lan:
            print(f"같은 Wi-Fi의 휴대폰: http://{lan_address()}:{args.port}/web", flush=True)
        if not args.no_browser:
            webbrowser.open(url + "/web")
        if args.no_voice:
            while True:
                if tunnel_process and tunnel_process.poll() is not None:
                    print("Tunnel이 종료되었어요. 연결 설정을 확인해 주세요.", flush=True)
                    return 1
                if server is not None and server.poll() is not None:
                    return 1
                if ollama_process is not None and ollama_process.poll() is not None:
                    return 1
                time.sleep(0.5)
        else:
            voice = subprocess.Popen([sys.executable, str(PC / "voice_assistant_entry.py")], cwd=PC, env=env)
            children.append(voice)
            while voice.poll() is None:
                if tunnel_process and tunnel_process.poll() is not None:
                    print("Tunnel이 종료되어 상시 실행을 다시 시작합니다.", flush=True)
                    return 1
                if server is not None and server.poll() is not None:
                    print("서버가 종료되어 음성 클라이언트도 종료합니다.", flush=True)
                    return 1
                if ollama_process is not None and ollama_process.poll() is not None:
                    print("로컬 AI가 종료되어 상시 실행을 다시 시작합니다.", flush=True)
                    return 1
                time.sleep(0.25)
            return voice.returncode
    except KeyboardInterrupt:
        return 0
    finally:
        if tunnel_process is not None:
            children.append(tunnel_process)
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
        for child in reversed(children):
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        if sleep_guard is not None and sleep_guard.poll() is None:
            sleep_guard.terminate()
            sleep_guard.wait(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
