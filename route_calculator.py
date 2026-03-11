"""
경로/이동 시간 계산 모듈 (사용자 힌트 파싱 + 기본값 방식)

API 비용 없이 사용자가 말한 힌트를 파싱하거나 기본값을 사용합니다.
나중에 지도 API 연동 시 이 모듈을 확장하면 됩니다.
"""

import re
from typing import Optional


def parse_transport_hint(text: str) -> Optional[str]:
    """
    사용자 말에서 교통수단 힌트를 파싱.
    반환: "walking", "driving", "transit", None
    """
    text_lower = text.lower()
    
    # 도보 관련 키워드
    if any(k in text_lower for k in ("도보", "걸어서", "걸어", "걸을", "걸어가", "걸어서 가")):
        return "walking"
    
    # 차량 관련 키워드
    if any(k in text_lower for k in ("차로", "차로 가", "자동차", "운전", "드라이브", "차 타고")):
        return "driving"
    
    # 대중교통 관련 키워드
    if any(k in text_lower for k in ("지하철", "버스", "대중교통", "전철", "지하철 타고", "버스 타고", "대중교통으로")):
        return "transit"
    
    return None


def parse_time_hint(text: str) -> Optional[int]:
    """
    사용자 말에서 이동 시간 힌트를 파싱 (분 단위).
    예: "30분 걸려", "1시간 거리", "40분" 등
    
    반환: 분 단위 정수, 없으면 None
    """
    # 패턴 1: "30분", "40분 걸려", "1시간 거리" 등
    patterns = [
        r"(\d+)\s*분.*(걸려|거리|가는데|소요)",
        r"(\d+)\s*분",
        r"(\d+)\s*시간.*(걸려|거리|가는데|소요)",
        r"(\d+)\s*시간",
    ]
    
    for pattern in patterns:
        m = re.search(pattern, text)
        if m:
            try:
                num = int(m.group(1))
                if "시간" in pattern or "시간" in text:
                    return num * 60  # 시간 → 분
                return num
            except (ValueError, IndexError):
                continue
    
    return None


def get_route_times(
    origin: str,
    destination: str,
    user_text: Optional[str] = None,
) -> dict[str, int]:
    """
    이동 시간 계산 (사용자 힌트 파싱 + 기본값).
    
    Args:
        origin: 출발지 (현재는 사용 안 함, 나중에 API 연동 시 사용)
        destination: 도착지 (일정 location)
        user_text: 사용자가 말한 전체 텍스트 (힌트 파싱용)
    
    Returns:
        {
            "walking": 45,    # 분 단위
            "driving": 15,
            "transit": 25,
            "selected": "driving"  # 파싱된 교통수단 (없으면 None)
        }
    """
    result = {
        "walking": None,
        "driving": None,
        "transit": None,
        "selected": None,
    }
    
    if user_text:
        # 1) 교통수단 힌트 파싱
        transport = parse_transport_hint(user_text)
        if transport:
            result["selected"] = transport
        
        # 2) 시간 힌트 파싱
        time_minutes = parse_time_hint(user_text)
        if time_minutes:
            # 시간 힌트가 있으면, 선택된 교통수단에만 적용
            if transport:
                result[transport] = time_minutes
            else:
                # 교통수단 힌트가 없으면 기본값으로 차량 시간으로 간주
                result["driving"] = time_minutes
                result["selected"] = "driving"
    
    # 3) 기본값 설정 (힌트가 없거나 일부만 있는 경우)
    # 일반적인 도시 내 이동 기준 대략적 추정
    if result["driving"] is None:
        result["driving"] = 30  # 기본 30분
    
    if result["walking"] is None:
        # 도보는 차량의 2~3배 정도로 가정
        result["walking"] = result["driving"] * 2
    
    if result["transit"] is None:
        # 대중교통은 차량과 비슷하거나 조금 더 걸림
        result["transit"] = int(result["driving"] * 1.2)
    
    return result


def format_route_times_message(route_times: dict[str, int]) -> str:
    """
    이동 시간 정보를 사용자에게 읽어줄 메시지로 포맷팅.
    """
    walking = route_times.get("walking", 0)
    driving = route_times.get("driving", 0)
    transit = route_times.get("transit", 0)
    selected = route_times.get("selected")
    
    parts = []
    
    if selected:
        # 교통수단이 선택되었으면 그걸 강조
        if selected == "walking":
            parts.append(f"도보로 약 {walking}분 걸려요.")
        elif selected == "driving":
            parts.append(f"차로 약 {driving}분 걸려요.")
        elif selected == "transit":
            parts.append(f"대중교통으로 약 {transit}분 걸려요.")
    else:
        # 선택되지 않았으면 모든 옵션 제시
        parts.append(f"도보로 약 {walking}분, 차로 약 {driving}분, 대중교통으로 약 {transit}분 걸려요.")
    
    if not selected:
        parts.append("뭐로 가실 건가요?")
    
    return " ".join(parts)


def calculate_departure_time(
    event_start: str,
    commute_minutes: int,
    prep_minutes: int = 10,
) -> tuple[str, str]:
    """
    일정 시작 시간 기준으로 출발 시간을 계산.
    
    Args:
        event_start: 일정 시작 시간 (ISO8601)
        commute_minutes: 이동 시간 (분)
        prep_minutes: 준비 시간 (분, 기본 10분)
    
    Returns:
        (departure_time_iso, departure_time_korean)
    """
    from datetime import datetime, timedelta
    
    try:
        start_dt = datetime.fromisoformat(event_start)
    except Exception:
        return None, None
    
    total_before = timedelta(minutes=commute_minutes + prep_minutes)
    departure_dt = start_dt - total_before
    
    # 한국어 시간 포맷
    hour = departure_dt.hour
    minute = departure_dt.minute
    ampm = "오전" if hour < 12 else "오후"
    h12 = hour % 12
    if h12 == 0:
        h12 = 12
    if minute == 0:
        korean_time = f"{ampm} {h12}시"
    else:
        korean_time = f"{ampm} {h12}시 {minute}분"
    
    return departure_dt.isoformat(timespec="seconds"), korean_time
