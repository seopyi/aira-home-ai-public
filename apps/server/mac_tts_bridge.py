from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except Exception:
        return default


def _json_response(handler: BaseHTTPRequestHandler, status: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class _BridgeHandler(BaseHTTPRequestHandler):
    bridge_token = ""
    default_voice = ""
    default_rate = 185
    timeout_sec = 20

    def log_message(self, format: str, *args: object) -> None:
        print(f"[aria-tts-bridge] {self.address_string()} - {format % args}")

    def do_GET(self) -> None:
        if self.path.rstrip("/") != "/health":
            _json_response(self, HTTPStatus.NOT_FOUND, {"ok": False, "error": "not-found"})
            return

        _json_response(
            self,
            HTTPStatus.OK,
            {
                "ok": True,
                "service": "aria-mac-tts-bridge",
                "say_available": bool(shutil.which("say")),
                "default_voice": self.default_voice or None,
                "default_rate": self.default_rate,
            },
        )

    def do_POST(self) -> None:
        if self.path.rstrip("/") != "/speak":
            _json_response(self, HTTPStatus.NOT_FOUND, {"ok": False, "error": "not-found"})
            return

        if self.bridge_token:
            provided = self.headers.get("X-Aria-Bridge-Token", "")
            if provided != self.bridge_token:
                _json_response(self, HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "invalid-token"})
                return

        content_length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(content_length) if content_length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            _json_response(self, HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid-json"})
            return

        text = str(payload.get("text") or "").strip()
        if not text:
            _json_response(self, HTTPStatus.BAD_REQUEST, {"ok": False, "error": "text-required"})
            return

        voice = str(payload.get("voice") or self.default_voice or "").strip()
        rate = payload.get("rate")
        try:
            rate_value = int(rate) if rate is not None else self.default_rate
        except Exception:
            rate_value = self.default_rate

        result = speak_text(text=text, voice=voice, rate=rate_value, timeout_sec=self.timeout_sec)
        status = HTTPStatus.OK if result.get("ok") else HTTPStatus.INTERNAL_SERVER_ERROR
        _json_response(self, status, result)


def speak_text(*, text: str, voice: str = "", rate: int = 185, timeout_sec: int = 20) -> dict[str, Any]:
    if not shutil.which("say"):
        return {
            "ok": False,
            "error": "say-not-found",
            "message": "macOS 'say' command is not available on this host.",
        }

    base_cmd = ["say"]
    if voice:
        base_cmd.extend(["-v", voice])
    if rate > 0:
        base_cmd.extend(["-r", str(rate)])
    base_cmd.append(text)

    try:
        subprocess.run(base_cmd, check=True, timeout=timeout_sec)
        return {
            "ok": True,
            "engine": "say",
            "voice": voice or None,
            "rate": rate,
            "spoken_text": text,
        }
    except subprocess.CalledProcessError as exc:
        if voice:
            fallback_cmd = ["say"]
            if rate > 0:
                fallback_cmd.extend(["-r", str(rate)])
            fallback_cmd.append(text)
            try:
                subprocess.run(fallback_cmd, check=True, timeout=timeout_sec)
                return {
                    "ok": True,
                    "engine": "say",
                    "voice": None,
                    "rate": rate,
                    "spoken_text": text,
                    "fallback_used": True,
                    "warning": f"Voice '{voice}' failed and bridge fell back to the system default voice.",
                }
            except Exception as fallback_exc:
                return {
                    "ok": False,
                    "error": "say-failed",
                    "message": str(fallback_exc),
                    "voice": voice,
                }
        return {
            "ok": False,
            "error": "say-failed",
            "message": str(exc),
            "voice": voice or None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": "bridge-exception",
            "message": str(exc),
            "voice": voice or None,
        }


def run_server(*, host: str, port: int, voice: str, rate: int, token: str, timeout_sec: int) -> None:
    handler = type(
        "AriaMacTTSHandler",
        (_BridgeHandler,),
        {
            "bridge_token": token,
            "default_voice": voice,
            "default_rate": rate,
            "timeout_sec": timeout_sec,
        },
    )
    server = ThreadingHTTPServer((host, port), handler)
    print(
        f"[aria-tts-bridge] listening on http://{host}:{port} "
        f"voice={voice or 'system-default'} rate={rate} token={'set' if token else 'none'}"
    )
    server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description="ARIA Mac mini host TTS bridge")
    parser.add_argument("--host", default=os.getenv("ARIA_TTS_BRIDGE_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=_env_int("ARIA_TTS_BRIDGE_PORT", 8012))
    parser.add_argument("--voice", default=os.getenv("ARIA_TTS_BRIDGE_VOICE", "Yuna"))
    parser.add_argument("--rate", type=int, default=_env_int("ARIA_TTS_BRIDGE_RATE", 185))
    parser.add_argument("--token", default=os.getenv("ARIA_TTS_BRIDGE_TOKEN", ""))
    parser.add_argument("--timeout", type=int, default=_env_int("ARIA_TTS_BRIDGE_SAY_TIMEOUT_SEC", 20))
    args = parser.parse_args()

    run_server(
        host=args.host,
        port=args.port,
        voice=args.voice,
        rate=args.rate,
        token=args.token,
        timeout_sec=args.timeout,
    )


if __name__ == "__main__":
    main()
