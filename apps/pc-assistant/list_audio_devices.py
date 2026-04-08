"""
오디오 장치 목록 출력 (config.py 설정 시 참고용)

Windows/Linux/라즈베리파이에서 마이크·스피커 장치명 확인:
  python list_audio_devices.py

config.py의 INPUT_DEVICE, OUTPUT_DEVICE에 인덱스 또는 이름을 지정할 수 있습니다.
"""

import sounddevice as sd

print("=" * 60)
print("  오디오 장치 목록 (config.py 설정 시 참고)")
print("=" * 60)
print(sd.query_devices())
print("=" * 60)
print("  기본 입력(마이크):", sd.default.device[0])
print("  기본 출력(스피커):", sd.default.device[1])
print("=" * 60)
