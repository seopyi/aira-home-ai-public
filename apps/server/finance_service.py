"""Free deterministic finance commands and a private local import API."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from datetime import timedelta
import hmac
import os
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from aria_core.db import finance
from aria_core.time_utils import now_local
from aria_core.text.domain import normalize_domain_text
from .nlp.date_parser import parse_date_only, parse_date_range
from .sleep_conversation import _day


def is_finance_request(text: str) -> bool:
    normalized = normalize_domain_text(text)
    return is_personal_briefing(normalized) or bool(re.search(r"지출|소비(?:\s|$|한|금액|내역)|카드\s*(?:값|대금|청구)|가계부|돈\s*관리|원\s*(?:썼|사용했|결제했|지출했)|얼마.*썼", normalized))


def is_personal_briefing(text: str) -> bool:
    return bool(re.search(r"(?:종합|생활).*브리핑|브리핑.*(?:종합|생활)", text))


def personal_finance_briefing(user_id: str) -> str:
    today = now_local().date()
    current = finance.summary(user_id=user_id, start=today.isoformat(), end=today.isoformat())
    upcoming = finance.summary(user_id=user_id, start=today.isoformat(), end=(today + timedelta(days=7)).isoformat())
    parts = []
    if current["entries"]:
        parts.append(f"오늘 기록된 지출은 {current['expense_krw']:,}원이에요.")
    if upcoming["card_bills"]:
        nearest = upcoming["card_bills"][0]
        parts.append(f"등록된 카드 결제일 중 가장 가까운 것은 {nearest['due_on']} {nearest['card_name']} {nearest['amount_krw']:,}원이에요.")
    if not parts:
        return "오늘의 지출이나 앞으로 일주일의 카드 청구액은 아직 등록된 내역이 없어요."
    return " ".join(parts) + " 직접 기록한 내역 기준이에요."


def require_finance_access(request: Request) -> None:
    # Forwarded requests are not local merely because the proxy is on this Mac.
    from .security import is_direct_local_request
    if is_direct_local_request(request):
        return
    expected = os.getenv("ARIA_FINANCE_API_TOKEN", "").strip()
    authorization = request.headers.get("authorization", "")
    provided = authorization[len("Bearer "):] if authorization.startswith("Bearer ") else ""
    if not expected or not hmac.compare_digest(expected, provided):
        raise HTTPException(403, "돈 관리는 이 Mac의 비서에서 사용할 수 있어요. 외부 접속에는 금융 조회 인증 설정이 필요해요.")


def _money(text: str) -> int | None:
    match = re.search(r"(?<![\d,.\-])(\d[\d,.\s억만천백]*)\s*원", text)
    if not match:
        return None
    tokens = re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*(억|만|천|백)?", match.group(1))
    try:
        total = sum((Decimal(number.replace(",", "")) * {"억": 10**8, "만": 10**4, "천": 1000, "백": 100, "": 1}[unit] for number, unit in tokens), Decimal(0))
        if total != total.to_integral_value() or total <= 0 or total > 10**12:
            return None
        return int(total)
    except (InvalidOperation, ValueError):
        return None


def handle_finance_text(text: str, user_id: str) -> tuple[str, bool]:
    now = now_local()
    amount = _money(text)
    bill = bool(re.search(r"카드\s*(?:값|대금|청구)", text))
    record = bool(re.search(r"썼어|썼어요|사용했|결제했|지출했|기록해|등록해|저장해", text)) and not bool(re.search(r"얼마|얼마나|몇\s*원", text))
    if record:
        if amount is None:
            return "금액을 원 단위로 알려주세요. 예: '점심에 12000원 썼어'.", False
        if bill:
            if not re.search(r"\d{1,2}\s*일|오늘|내일|모레", text):
                return "카드값을 낼 결제일도 알려주세요. 예: '신한카드 카드값 30만원, 10월 25일로 기록해줘'.", False
            due = parse_date_only(text, now=now)
            if due is None:
                return "카드 결제일을 확인하지 못했어요. 월과 일을 알려주세요.", False
            card = re.search(r"([가-힣A-Za-z]+카드)(?!값)", text)
            name = card.group(1) if card else "카드"
            finance.save_card_bill(user_id=user_id, card_name=name, due_on=due.isoformat(), amount_krw=amount)
            return f"{name} 청구액 {amount:,}원을 {due.month}월 {due.day}일 결제 예정으로 기록했어요.", True
        try:
            day = _day(text, now) if re.search(r"그저께|그제|어제|어젯|오늘|\d{1,2}\s*월\s*\d{1,2}\s*일", text) else now.date()
        except ValueError:
            day = None
        if day is None or day > now.date():
            return "사용한 날짜를 확인하지 못했어요. 오늘이나 과거 날짜로 말씀해 주세요.", False
        finance.add_entry(user_id=user_id, amount_krw=amount, description=text[:300], occurred_on=day.isoformat(), payment_method="card" if "카드" in text else "unspecified")
        return f"{day.month}월 {day.day}일 지출 {amount:,}원을 기록했어요.", True
    period = parse_date_range(text, now=now)
    if "오늘" in text:
        period = (now.date(), now.date())
    result = finance.summary(user_id=user_id, start=period[0].isoformat() if period else None, end=period[1].isoformat() if period else None)
    if bill:
        bills = result["card_bills"]
        if not bills:
            return "그 기간에 직접 등록한 카드 청구 내역이 없어요. 은행·카드사에서 자동 조회한 금액은 아니에요.", False
        details = ", ".join(f"{row['due_on']} {row['card_name']} {row['amount_krw']:,}원" for row in bills)
        return f"등록된 카드값은 총 {result['card_bill_krw']:,}원이에요. {details}. 직접 등록한 내역 기준이에요.", False
    if not result["entries"]:
        return "그 기간에 기록된 지출이 아직 없어요. 실제로 돈을 쓰지 않았다는 뜻은 아니에요.", False
    return f"{result['start']}부터 {result['end']}까지 기록된 지출은 {result['expense_krw']:,}원이에요. 입력하거나 가져온 내역만 합산한 금액이에요.", False


router = APIRouter(prefix="/api/finance", tags=["finance"], dependencies=[Depends(require_finance_access)])


class EntryIn(BaseModel):
    user_id: str = "default"
    amount_krw: int = Field(gt=0, le=10**12, strict=True)
    description: str = Field(min_length=1, max_length=300)
    occurred_on: str | None = None
    kind: str = "expense"
    payment_method: str = "unspecified"


class CsvIn(BaseModel):
    user_id: str = "default"
    content: str = Field(max_length=256_000)


class BillIn(BaseModel):
    user_id: str = "default"
    card_name: str = Field(min_length=1, max_length=60)
    due_on: str
    amount_krw: int = Field(ge=0, le=10**12, strict=True)


@router.post("/card-bills")
def add_card_bill(body: BillIn):
    try:
        return {"id": finance.save_card_bill(**body.model_dump())}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/entries")
def add_finance_entry(body: EntryIn):
    try:
        return {"id": finance.add_entry(**body.model_dump())}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/import")
def import_finance_csv(body: CsvIn):
    try:
        return finance.import_csv(**body.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/summary")
def finance_summary(user_id: str = "default", start: str | None = None, end: str | None = None):
    try:
        return finance.summary(user_id=user_id, start=start, end=end)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
