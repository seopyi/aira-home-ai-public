"""
PC 제어 모듈 — 웹사이트/앱 열기, 절전/잠금/종료.

Windows / macOS 지원. 서버 왕복 없이 즉시 로컬 실행.
"""
from __future__ import annotations

import subprocess
import sys
import webbrowser

_IS_MAC = sys.platform == "darwin"

_SITE_MAP: dict[str, str] = {
    "네이버": "https://naver.com",
    "구글": "https://google.com",
    "유튜브뮤직": "https://music.youtube.com",
    "유튜브 뮤직": "https://music.youtube.com",
    "유튜브": "https://youtube.com",
    "넷플릭스": "https://netflix.com",
    "카카오": "https://kakao.com",
    "깃허브": "https://github.com",
    "github": "https://github.com",
    "지메일": "https://mail.google.com",
    "gmail": "https://mail.google.com",
    "날씨": "https://weather.naver.com",
    "쿠팡": "https://coupang.com",
    "당근마켓": "https://daangn.com",
    "당근": "https://daangn.com",
    "트위터": "https://twitter.com",
    "인스타": "https://instagram.com",
    "인스타그램": "https://instagram.com",
    "클로드": "https://claude.ai",
    "챗지피티": "https://chatgpt.com",
    "chatgpt": "https://chatgpt.com",
    "뤼튼": "https://wrtn.ai",
}

_APP_MAP_WIN: dict[str, str] = {
    "카카오톡": "KakaoTalk.exe",
    "탐색기": "explorer.exe",
    "파일탐색기": "explorer.exe",
    "메모장": "notepad.exe",
    "계산기": "calc.exe",
    "터미널": "wt.exe",
    "윈도우터미널": "wt.exe",
    "cmd": "cmd.exe",
    "파워셸": "powershell.exe",
    "powershell": "powershell.exe",
    "작업관리자": "taskmgr.exe",
    "작업 관리자": "taskmgr.exe",
    "설정": "ms-settings:",
}

_APP_MAP_MAC: dict[str, str] = {
    "카카오톡": "KakaoTalk",
    "탐색기": "Finder",
    "파일탐색기": "Finder",
    "파인더": "Finder",
    "메모장": "Notes",
    "메모": "Notes",
    "계산기": "Calculator",
    "터미널": "Terminal",
    "사파리": "Safari",
    "크롬": "Google Chrome",
    "설정": "System Settings",
    "활성상태보기": "Activity Monitor",
    "음악앱": "Music",
}

_APP_MAP: dict[str, str] = _APP_MAP_MAC if _IS_MAC else _APP_MAP_WIN


def try_open_website(text: str) -> tuple[bool, str] | None:
    """
    텍스트에서 사이트명 감지 → 브라우저로 열기.
    매칭되지 않으면 None 반환.
    """
    for keyword, url in _SITE_MAP.items():
        if keyword in text:
            webbrowser.open(url)
            return True, f"{keyword} 열었어요! 🌐"
    return None


def try_open_app(text: str) -> tuple[bool, str] | None:
    """
    텍스트에서 앱명 감지 → 실행.
    매칭되지 않으면 None 반환.
    """
    for keyword, exe in _APP_MAP.items():
        if keyword in text:
            try:
                if _IS_MAC:
                    subprocess.Popen(["open", "-a", exe])
                elif exe.startswith("ms-"):
                    subprocess.Popen(["start", exe], shell=True)
                else:
                    subprocess.Popen(exe, shell=True)
                return True, f"{keyword} 실행했어요."
            except Exception as e:
                return False, f"{keyword} 실행 실패: {e}"
    return None


def sleep_pc() -> tuple[bool, str]:
    """절전 모드."""
    try:
        if _IS_MAC:
            subprocess.Popen(["pmset", "sleepnow"])
        else:
            subprocess.Popen(
                ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
                shell=False,
            )
        return True, "절전 모드로 전환할게요. 잘 쉬세요! 😴"
    except Exception as e:
        return False, f"절전 모드 전환 실패: {e}"


def lock_pc() -> tuple[bool, str]:
    """화면 잠금."""
    try:
        if _IS_MAC:
            subprocess.Popen([
                "/System/Library/CoreServices/Menu Extras/User.menu/Contents/Resources/CGSession",
                "-suspend",
            ])
        else:
            subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"], shell=False)
        return True, "화면을 잠갔어요."
    except Exception as e:
        return False, f"화면 잠금 실패: {e}"


def shutdown_pc(delay_seconds: int = 30) -> tuple[bool, str]:
    """PC 종료 (Windows: 예약 / macOS: 즉시 — 자동화 권한 필요)."""
    try:
        if _IS_MAC:
            # 시스템 이벤트 경유 정상 종료. 최초 1회 자동화 권한 허용 필요.
            subprocess.run(
                ["osascript", "-e", 'tell app "System Events" to shut down'],
                check=True, capture_output=True,
            )
            return True, "지금 종료할게요."
        subprocess.run(
            f"shutdown /s /t {delay_seconds}", shell=True, check=True
        )
        return True, f"{delay_seconds}초 후에 종료할게요. '종료 취소'라고 하면 취소돼요."
    except Exception as e:
        return False, f"종료 실패: {e}"


def cancel_shutdown() -> tuple[bool, str]:
    """예약된 종료 취소 (Windows 전용 — macOS는 즉시 종료라 예약 없음)."""
    if _IS_MAC:
        return False, "맥에서는 종료 예약이 없어서 취소할 게 없어요."
    result = subprocess.run("shutdown /a", shell=True, capture_output=True)
    if result.returncode == 0:
        return True, "종료를 취소했어요."
    return False, "취소할 종료 명령이 없어요."


# ── 통합 처리 ──────────────────────────────────────────────────────────────

_PC_PATTERNS: list[tuple[str, str]] = [
    # (패턴 키워드 세트 설명, action_key)
    # 절전
    ("절전|잠자기|절전모드|잠자기 모드", "sleep"),
    # 화면 잠금
    ("화면 잠금|잠가줘|잠궈줘|화면잠금|화면 꺼줘", "lock"),
    # 종료
    ("컴퓨터 꺼줘|피씨 꺼줘|pc 꺼줘|종료해줘|시스템 종료", "shutdown"),
    # 종료 취소
    ("종료 취소|shutdown 취소|종료취소", "cancel_shutdown"),
]


def handle_pc_command(text: str) -> tuple[bool, str] | None:
    """
    text에서 PC 제어 명령을 감지해 실행.
    처리됐으면 (ok, message), 해당 없으면 None.
    """
    import re

    if re.search(r'''["'“”‘’「」『』]''', text):
        return None
    from wake_word_listener import extract_wake_phrase
    alias, command = extract_wake_phrase(text)
    if alias and command:
        text = command
    text = text.strip()
    opening = re.fullmatch(
        r"(.+?)\s*(?:을|를)?\s*(?:좀\s*)?"
        r"(?:열어|켜|띄워|보여|실행해|접속해?)\s*(?:줘(?:요)?|주세요|줄래(?:요)?)?[.!?]*", text,
    )
    if opening:
        target = re.sub(r"\s+", "", opening[1]).lower()
        if target in {re.sub(r"\s+", "", name).lower() for name in _APP_MAP}:
            return try_open_app(opening[1])
        if target in {re.sub(r"\s+", "", name).lower() for name in _SITE_MAP}:
            return try_open_website(opening[1])

    # A mention inside a schedule, question, quotation or compound instruction
    # must never put the always-on assistant to sleep or shut down its host.
    t = re.sub(r"\s+", "", text.lower())
    ending = r"(?:줘(?:요)?|주세요|줄래(?:요)?)?[.!?]*"
    if re.fullmatch(r"(?:컴퓨터|피씨|pc)?(?:절전모드|절전|잠자기모드|잠자기)(?:로)?(?:전환해|바꿔|해|들어가)?" + ending, t):
        return sleep_pc()
    if re.fullmatch(r"(?:컴퓨터|피씨|pc)?(?:화면)?(?:잠가|잠궈|잠금해?)" + ending, t):
        return lock_pc()
    if re.fullmatch(r"(?:컴퓨터|피씨|pc)?(?:종료|shutdown)(?:예약)?취소(?:해)?" + ending, t):
        return cancel_shutdown()
    if re.fullmatch(r"(?:컴퓨터|피씨|pc|시스템)(?:꺼|종료(?:해)?)" + ending, t):
        return shutdown_pc()

    return None
