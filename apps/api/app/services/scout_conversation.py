"""Determine which chat requests can inherit the active question's conditions."""

import re

from app.services.scout_attack_chat import attack_followup, parse_budget, prefers_gold_grades
from app.services.scout_card_compare import ROLE_SLOTS
from app.services.scout_lineup import parse_formation
from app.services.scout_notices import normalized
from app.services.scout_upgrade import grade_policy


_NEW_TOPIC = re.compile(
    r'^\s*(?:새(?:로운)?\s*질문(?:으로)?|다른\s*질문(?:으로)?|'
    r'(?:앞|이전)\s*(?:질문|대화|조건)(?:과|이랑|은|는|을)?\s*(?:별개로|빼고|무시하고)|별개로)'
    r'[\s,.!?]*'
)
_REUSE = re.compile(r'같은(?:조건|예산|기준)|(?:기존|이전|그)(?:조건|예산|기준)|그대로|다시(?:짜|찾|추천|비교)')
_BUDGET_FRAGMENT = re.compile(
    r'(?:그럼|그러면|이번엔)?(?:구매)?(?:예산(?:은|을|도|만)?)?'
    r'(?:\d+조(?:\d+억)?|\d+억)(?:bp)?(?:이하|까지)?(?:면|이면|은|는|으로|로|만|으로도)?'
    r'(?:바꿔줘|늘려줘|낮춰줘)?'
)
_POSITION_FRAGMENT = re.compile(r'(?:그럼|그러면|이번엔)?(?:' + '|'.join(
    position.lower() for slots in ROLE_SLOTS.values() for position in slots
) + r')(?:은|는|으로|로|도)?')
_NON_CONDITION = re.compile(r'시세|가격|얼마|효과|발동|패치|훈련코치|확률|추천이유|장단점|어때|어떤지|뭐가좋')
_CANDIDATE_REFERENCE = re.compile(r'후보|교체안|(?:이|그)선수|(?:이|그)카드|(?:첫|두|세)(?:번)?째|^\d{1,2}번')
_CANDIDATE_CHANGE = re.compile(r'특성(?:팀컬러|팀캐미)|필수(?:금색)?특성|교체조건|후보만')
_AMBIGUOUS = re.compile(
    r'(?:그럼|그러면|그렇다면|이어서|이번엔)?'
    r'(?:어떤게(?:더)?(?:좋아|나아)|뭐가(?:더)?(?:좋아|나아)|어느쪽(?:이|을)(?:좋아|추천해|골라)|'
    r'(?:그|이|저)거(?:로|대로|는|어때)?|그렇게|둘중하나|같은조건으로|추천해줘|왜(?:그래|좋아|추천해)?)(?:요)?'
)


def split_new_topic(message: str) -> tuple[str, bool]:
    remainder, reset = _NEW_TOPIC.subn('', message, count=1)
    return remainder.strip() or message, bool(reset)


def missing_question_detail(message: str, *, has_feed: bool = False) -> tuple[str, str] | None:
    text = normalized(message)
    if re.fullmatch(r'(?:내|현재|우리)(?:팀|스쿼드)(?:에서|에)?(?:바꿀(?:부분|자리)(?:이)?(?:있는지)?(?:알려줘)?|뭐가부족해|보강추천)', text):
        detail = ('보강을 먼저 보고 싶은 자리를 골라주세요. 예를 들어 “센터백 한 자리”만 알려주면 돼요.' if has_feed else
                  '현재 팀에서 어느 자리부터 볼까요? 그 자리에 쓰는 선수 이름과 팀컬러를 알려주세요. 공개 피드를 연결하면 선발을 바로 확인할 수 있어요.')
        return 'upgrade', detail
    if parse_budget(message) and re.fullmatch(r'(?:그럼|그러면)?[\d.]+(?:조(?:[\d.]+억)?|억)(?:bp|비피)?(?:가|이)?(?:필요하면|이면|으로|로)?', text):
        amount = re.search(r'[\d.]+(?:조(?:[\d.]+억)?|억)', text)[0]
        return 'other', f'{amount} BP를 마련하는 데 필요한 결제액이 궁금한가요? 이미 보유한 예산이라면 어떤 포지션에 쓸지 알려주세요.'
    if re.fullmatch(r'(?:그럼|그러면)?(?:둘|두선수)(?:다|모두)(?:[1-9]|1[0-3])(?:카|강)', text):
        return 'card_compare', '같은 강화로 맞출 두 선수의 이름을 알려주세요. 시즌이 정해졌다면 같이 적어주세요.'
    return None


def _budget_fragment(message: str, text: str) -> bool:
    return bool(_BUDGET_FRAGMENT.fullmatch(text) and parse_budget(message))


def _formation_fragment(message: str, text: str) -> bool:
    formation = parse_formation(message)
    if not formation:
        return False
    digits = formation.replace('-', '')
    return bool(re.fullmatch(r'(?:그럼|그러면|이번엔)?' + digits + r'(?:으로|로)?(?:는|은|도|바꿔줘|다시)?', text))


def candidate_followup(message: str, intent: str | None, has_session: bool, number: int) -> str | None:
    text = normalized(message)
    if intent == 'explain' or (
        intent is None and _CANDIDATE_REFERENCE.search(text)
        and (number or re.search(r'왜|추천이유|장단점|시세', text))
    ):
        return 'explain'
    if intent not in (None, 'change'):
        return None
    if _CANDIDATE_CHANGE.search(text) and re.search(r'허용|유지|변경|해제|다시|제외|추천|포기|없어도', text):
        return 'change'
    if not has_session and (_budget_fragment(message, text) or grade_policy(message) is not None
                            or intent == 'change' and _REUSE.search(text)):
        return 'change'
    return None


def settings_followup(message: str, intent: str | None, session: dict, feed_id: str | None) -> str | None:
    if not session:
        return None
    text = normalized(message)
    reuse = _REUSE.search(text)
    if session.get('attack_settings'):
        if intent == 'lineup' and _formation_fragment(message, text):
            return 'attack_compare'
        attack_budget_update = (session['attack_settings'].get('squad_budget')
                                and re.match(r'(?:그럼|그러면|이번엔)?공격진(?:구매)?예산', text))
        if (intent in (None, 'change') or intent == 'attack_compare' and (reuse or attack_budget_update)) and attack_followup(message):
            return 'attack_compare'
    if session.get('upgrade_settings') is None or session.get('feed_id') != feed_id:
        return None
    if intent == 'upgrade' and reuse:
        return 'upgrade'
    if intent in (None, 'change') and not _NON_CONDITION.search(text):
        if (_budget_fragment(message, text) or _POSITION_FRAGMENT.fullmatch(text)
                or grade_policy(message) is not None or prefers_gold_grades(message)
                or (_CANDIDATE_CHANGE.search(text) and re.search(r'허용|유지|변경|포기|없어도', text))
                or re.fullmatch(r'(?:그럼|그러면)?(?:예산)?더(?:써|쓰면|써서)(?:줘|추천해줘)?', text)):
            return 'upgrade'
    return None


def ambiguous_followup(message: str) -> bool:
    return bool(_AMBIGUOUS.fullmatch(normalized(message)))
