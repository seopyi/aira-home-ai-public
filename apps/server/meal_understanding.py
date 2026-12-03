"""Extract food names and stated portions from positive Korean meal reports."""
from dataclasses import dataclass
import re

from aria_core.text.domain import _parse_korean_number_token


MEAL_TYPES = {'아침': 'breakfast', '점심': 'lunch', '저녁': 'dinner', '간식': 'snack'}
MEAL_MARKER = re.compile(
    r'(?<!\w)(?P<meal>아침|점심|저녁|간식)(?:\s*식사)?'
    r'(?=\s|으?로|에|엔|은|는|을|를|먹|[,.!?]|$)(?:\s*(?:으로|로|에는|에서|에|엔|은|는|을|를))?'
)
EATEN = re.compile(
    r'(?:먹었(?:어요|어|습니다|음|다|네|고)?|먹음|먹었다|먹고\s*왔어|식사했(?:어요|어|음|습니다|고))'
    r'(?:\s*(?:기록|저장)\s*(?:해\s*줘|해\s*주세요))?[.!~\s]*$'
)
_PORTION = re.compile(
    r'(?P<name>.+?)\s*(?P<number>\d{1,5}(?:\.\d{1,3})?|[한두세네]|하나|둘|셋|넷|[일이삼사오육칠팔구십]+)'
    r'\s*(?P<unit>개|그릇|접시|인분|조각|장|줄|컵|잔|병|팩|통|kg|g|m[lL]|그램|밀리리터)$'
)
_COUNT = re.compile(r'(?P<name>.+?)\s+(?P<number>하나|둘|셋|넷)$')
_SEPARATOR = re.compile(r'\s*[,，·]\s*|\s*(?:이랑|랑|하고)\s+|(?<=\w)(?:와|과)\s+|\s+그리고\s+')
_CONTEXT = re.compile(
    r'^(?:(?:그제|어제|오늘|방금|아까|나|나는|내가|저는|제가|일단|대략|약)\s+'
    r'|\d{4}-\d{2}-\d{2}(?:에)?\s*|(?:\d{4}\s*년\s*)?\d{1,2}\s*월\s*\d{1,2}\s*일(?:에)?\s*)+'
)


@dataclass(frozen=True)
class Food:
    name: str
    quantity: int | float | None = None
    unit: str | None = None

    def label(self) -> str:
        return f'{self.name} {self.quantity}{self.unit}' if self.quantity is not None else self.name


def food(fragment: str) -> Food | None:
    fragment = re.sub(r'(?:을|를)\s*$', '', fragment.strip(' ,.!~')).strip()
    if not fragment or len(fragment) > 60:
        return None
    match = _PORTION.fullmatch(fragment) or _COUNT.fullmatch(fragment)
    if not match:
        return Food(fragment)
    name, number = match['name'].strip(), match['number']
    quantity = float(number) if '.' in number else _parse_korean_number_token(number)
    if not name or not quantity:
        return Food(fragment)
    unit = match.groupdict().get('unit') or '개'
    return Food(name, quantity, {'ml': 'mL', '밀리리터': 'mL', '그램': 'g'}.get(unit, unit))


def meal_details(text: str, *, without_clocks: str) -> tuple[str, list[Food]] | None:
    action = EATEN.search(without_clocks)
    if not action:
        return None
    contents = without_clocks[:action.start()]
    markers = list(MEAL_MARKER.finditer(contents))
    if len({match['meal'] for match in markers}) > 1:
        return None
    meal_type = MEAL_TYPES[markers[0]['meal']] if markers else 'unspecified'
    contents = MEAL_MARKER.sub(' ', contents)
    contents = _CONTEXT.sub('', contents.strip())
    contents = re.sub(r'(?<!\w)(?:식사(?:로|는|를)?|(?:쯤|정도)?에)\s*', ' ', contents).strip()
    foods = [item for fragment in _SEPARATOR.split(contents) if (item := food(fragment))]
    if not (markers or re.search(r'밥|식사', text) or any(item.quantity for item in foods)):
        return None
    return meal_type, foods
