"""
TP-Link Tapo 스마트 플러그 제어 모듈

재택/외출 모드 → 자동으로 전자기기 전원 제어.

지원 기기:
  - Tapo P100/P105/P110 (스마트 플러그)
  - Tapo L510/L530 (스마트 전구) - 동일 API

설치:
  pip install PyP100   # Tapo P100 시리즈
  # or
  pip install tapo     # 공식 Python 클라이언트 (최신)

설정 (.env):
  TAPO_EMAIL=your@email.com
  TAPO_PASSWORD=yourpassword
  TAPO_DEVICE_IP_거실=192.168.1.101
  TAPO_DEVICE_IP_모니터=192.168.1.102
  TAPO_DEVICE_IP_전기장판=192.168.1.103

자동 제어 시나리오:
  외출 감지  → 지정된 기기 전원 OFF
  귀가 감지  → 지정된 기기 전원 ON (선택)
  취침 감지  → 지정된 기기 전원 OFF
  기상 감지  → 지정된 기기 전원 ON (선택)

사용:
  from tapo_controller import TapoController
  ctrl = TapoController()
  ctrl.away_mode()      # 외출 시 끄기
  ctrl.home_mode()      # 귀가 시 켜기
  ctrl.sleep_mode()     # 취침 시 끄기
  ctrl.wake_mode()      # 기상 시 켜기
"""
from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger("tapo")


@dataclass
class TapoDevice:
    name: str
    ip: str
    turn_on_at_home: bool = False    # 귀가 시 자동 켜기
    turn_on_at_wake: bool = False    # 기상 시 자동 켜기
    turn_off_at_away: bool = True    # 외출 시 자동 끄기
    turn_off_at_sleep: bool = True   # 취침 시 자동 끄기


class TapoController:
    """
    Tapo 스마트 플러그 컨트롤러.
    .env에서 기기 목록을 자동으로 읽어들임.
    """

    def __init__(self):
        self._email = os.getenv("TAPO_EMAIL", "")
        self._password = os.getenv("TAPO_PASSWORD", "")
        self._devices: list[TapoDevice] = self._load_devices()
        self._tapo_lib = self._import_tapo()

        if not self._email or not self._password:
            logger.warning(
                "TAPO_EMAIL / TAPO_PASSWORD 미설정 → Tapo 제어 비활성\n"
                ".env에 추가: TAPO_EMAIL=... TAPO_PASSWORD=..."
            )
        if self._devices:
            logger.info("Tapo 기기 %d개 등록됨: %s",
                        len(self._devices), [d.name for d in self._devices])

    @property
    def is_available(self) -> bool:
        return bool(self._tapo_lib and self._email and self._password and self._devices)

    # ── 시나리오 API ────────────────────────────────────────────────────────

    def away_mode(self) -> None:
        """외출 모드: turn_off_at_away=True 기기 끄기"""
        targets = [d for d in self._devices if d.turn_off_at_away]
        if targets:
            logger.info("외출 모드: %s 끄기", [d.name for d in targets])
            self._batch_control(targets, on=False)

    def home_mode(self) -> None:
        """귀가 모드: turn_on_at_home=True 기기 켜기"""
        targets = [d for d in self._devices if d.turn_on_at_home]
        if targets:
            logger.info("귀가 모드: %s 켜기", [d.name for d in targets])
            self._batch_control(targets, on=True)

    def sleep_mode(self) -> None:
        """취침 모드: turn_off_at_sleep=True 기기 끄기"""
        targets = [d for d in self._devices if d.turn_off_at_sleep]
        if targets:
            logger.info("취침 모드: %s 끄기", [d.name for d in targets])
            self._batch_control(targets, on=False)

    def wake_mode(self) -> None:
        """기상 모드: turn_on_at_wake=True 기기 켜기"""
        targets = [d for d in self._devices if d.turn_on_at_wake]
        if targets:
            logger.info("기상 모드: %s 켜기", [d.name for d in targets])
            self._batch_control(targets, on=True)

    def toggle(self, device_name: str, on: bool) -> bool:
        """특정 기기 이름으로 켜기/끄기. 반환: 성공 여부"""
        device = next((d for d in self._devices if d.name == device_name), None)
        if not device:
            logger.warning("기기 '%s' 없음", device_name)
            return False
        return self._set_power(device, on)

    def get_status(self) -> list[dict]:
        """모든 기기 상태 조회"""
        result = []
        for device in self._devices:
            status = self._get_device_info(device)
            result.append({
                "name": device.name,
                "ip": device.ip,
                "on": status.get("device_on"),
                "error": status.get("error"),
            })
        return result

    # ── 내부 ────────────────────────────────────────────────────────────────

    def _batch_control(self, devices: list[TapoDevice], on: bool) -> None:
        """여러 기기를 병렬로 제어 (블로킹 방지)"""
        def _worker():
            for d in devices:
                self._set_power(d, on)
        threading.Thread(target=_worker, daemon=True).start()

    def _set_power(self, device: TapoDevice, on: bool) -> bool:
        if not self.is_available:
            return False
        try:
            plug = self._tapo_lib.TapoPlug(device.ip, self._email, self._password)
            if on:
                plug.turnOn()
            else:
                plug.turnOff()
            logger.info("Tapo %s → %s", device.name, "ON" if on else "OFF")
            return True
        except Exception:
            logger.exception("Tapo 제어 실패: %s", device.name)
            return False

    def _get_device_info(self, device: TapoDevice) -> dict:
        if not self.is_available:
            return {"error": "미설정"}
        try:
            plug = self._tapo_lib.TapoPlug(device.ip, self._email, self._password)
            info = plug.getDeviceInfo()
            return info.get("result", {})
        except Exception as e:
            return {"error": str(e)}

    def _load_devices(self) -> list[TapoDevice]:
        """
        .env에서 TAPO_DEVICE_IP_이름=IP 형식으로 기기 로드.
        예: TAPO_DEVICE_IP_거실=192.168.1.101
        """
        devices: list[TapoDevice] = []
        for key, value in os.environ.items():
            if key.startswith("TAPO_DEVICE_IP_"):
                name = key[len("TAPO_DEVICE_IP_"):]
                ip = value.strip()
                if ip:
                    # 켜기 설정: TAPO_TURN_ON_HOME_거실=1
                    turn_on_home = os.getenv(f"TAPO_TURN_ON_HOME_{name}", "0") == "1"
                    turn_on_wake = os.getenv(f"TAPO_TURN_ON_WAKE_{name}", "0") == "1"
                    devices.append(TapoDevice(
                        name=name,
                        ip=ip,
                        turn_on_at_home=turn_on_home,
                        turn_on_at_wake=turn_on_wake,
                    ))
        return devices

    @staticmethod
    def _import_tapo():
        """PyP100 or tapo 라이브러리 import 시도"""
        try:
            from PyP100 import PyP100 as tapo_lib
            return tapo_lib
        except ImportError:
            pass
        try:
            import tapo as tapo_lib
            return tapo_lib
        except ImportError:
            logger.info(
                "Tapo 라이브러리 미설치 → 스마트 플러그 제어 비활성\n"
                "설치: pip install PyP100"
            )
        return None


# ── 싱글턴 ──────────────────────────────────────────────────────────────────
_controller: Optional[TapoController] = None

def get_controller() -> TapoController:
    global _controller
    if _controller is None:
        _controller = TapoController()
    return _controller


if __name__ == "__main__":
    ctrl = get_controller()
    print(f"Tapo 사용 가능: {ctrl.is_available}")
    print(f"등록된 기기: {[d.name for d in ctrl._devices]}")
    if ctrl.is_available:
        print("\n기기 상태:")
        for s in ctrl.get_status():
            print(f"  {s['name']} ({s['ip']}): {'켜짐' if s.get('on') else '꺼짐'}")
