"""
TTS(음성 출력) 테스트

실행: python test_tts.py
"""

from dotenv import load_dotenv

load_dotenv()
from config import TTS_MODEL, TTS_VOICE

import os
import sys
import tempfile
from pathlib import Path

from openai import OpenAI


def main():
    if not os.getenv("OPENAI_API_KEY"):
        print("❌ .env에 OPENAI_API_KEY를 설정해 주세요.")
        return

    client = OpenAI()
    text = "안녕하세요. AI 비서 테스트입니다."
    print(f"TTS 테스트: {text}")
    print(f"모델: {TTS_MODEL}, 음성: {TTS_VOICE}")
    print("생성 중...")

    response = client.audio.speech.create(
        model=TTS_MODEL,
        voice=TTS_VOICE,
        input=text,
    )
    tmp = Path(tempfile.gettempdir()) / "jarvis_tts_test.mp3"
    tmp.write_bytes(response.content)
    print(f"저장: {tmp}")

    if sys.platform == "win32":
        os.startfile(tmp)
    elif sys.platform == "darwin":
        import subprocess
        subprocess.run(["afplay", str(tmp)], check=False)
    else:
        import subprocess
        subprocess.run(["ffplay", "-nodisp", "-autoexit", str(tmp)], check=False, capture_output=True)
    print("✅ 재생 완료 (또는 재생기 실행됨)")


if __name__ == "__main__":
    main()
