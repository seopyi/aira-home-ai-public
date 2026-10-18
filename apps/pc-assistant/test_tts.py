"""Free local speech smoke test. Run python test_tts.py."""
from config import LOCAL_TTS_VOICE, OUTPUT_DEVICE
from local_tts import speak


def main():
    text = "안녕하세요. 아리아 로컬 음성 출력 테스트입니다."
    print("무료 로컬 TTS 테스트:", text)
    print("재생 완료" if speak(text, voice=LOCAL_TTS_VOICE, output_device=OUTPUT_DEVICE) else "로컬 음성 출력 실패. 유료 폴백은 차단됩니다.")


if __name__ == "__main__":
    main()
