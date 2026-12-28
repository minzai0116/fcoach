from __future__ import annotations

from logging import getLogger

import os
import re
import time
from collections import OrderedDict
from threading import Lock
from uuid import uuid4

from app.models import ScoutSquadEditRequest
from app.services.attack_scout import WING_PAIR_SCOPE, chat_attack_summary, recommend_attack
from app.services.attack_search import start_search
from app.services.cache import CacheClient
from app.services.scout_attack_chat import attack_settings, parse_budget, prefers_gold_grades, team_color_question, trait_team_question
from app.services.scout_attacker import attacker_answer, attacker_followup, attacker_request, class_followup, personal_request
from app.services.scout_card_compare import (FOCUS_STATS, card_grade_followup, compare_cards, comparison_question,
                                            normalize_card_grades, refine_comparison, shared_grade_followup, uses_versus)
from app.services.scout_conversation import ambiguous_followup, candidate_followup, missing_question_detail, settings_followup, split_new_topic
from app.services.scout_currency import coupon_answer, currency_answer, evo_exchange_advice
from app.services.scout_feedback import Observation
from app.services.scout_fit import fit_reply
from app.services.scout_insights import ranker_insight, trend_insight
from app.services.scout_inference import CoachUnavailable, infer, model_name, remote_enabled
from app.services.scout_language import normalize_question
from app.services.scout_lineup import describe_lineup, lineup_question, parse_formation
from app.services.scout_notices import gameplay_announcement, maintenance_event_answer, mentioned_traits, normalized, patch_answer, patch_notices, retrieve_notices, trait_name
from app.services.scout_game_guide import guide_answer, guide_followup, training_guide_topic
from app.services.scout_group_compare import (Candidate, compare_groups, current_pair_request, extra_candidate, fixed_pair_request,
                                             comparison_conditions, comparison_edit, followup_style, remember_groups, request_groups, saved_groups)
from app.services.scout_personal import personal_advice, personal_topic, style_context
from app.services.scout_player_questions import (card_market_answer, card_role_answer, market_watch, market_watch_answer,
                                                 ovr_answer, ovr_request, season_upgrade_answer, season_upgrade_request)
from app.services.scout_position import position_followup, position_scout
from app.services.scout_review import build_review, review_choices, topic_review
from app.services.scout_shop import shop_answer, shop_best_followup, shop_budget_followup, shop_question, shop_target_followup
from app.services.scout_shop_purchases import reports_purchase
from app.services.scout_squad_chat import edit_squad, squad_reply
from app.services.scout_price import format_bp
from app.services.scout_traits import (advise_trait, defensive_trait_advice, trait_addition_question,
                                       trait_question_answer)
from app.services.scout_tactics import (
    compare_formations, crossing_feed_settings, crossing_tactic_question, crossing_tactics, recommend_tactics,
    tactic_question, tactic_style_request,
)
from app.services.scout_tactic_presets import GUIDE as TACTICS_GUIDE
from app.services.scout_team_names import mentions_common_team
from app.services.scout_training import training_answer, training_request
from app.services.scout_upgrade import grade_policy, upgrade_question, upgrade_settings
from app.services.squad_feed import SquadFeedError, get_public_feed
from app.services.squad_scout import METRIC_PRIORITIES, recommend_replacements


_EOK = 100_000_000
_TTL = 1800
_contexts = OrderedDict()
_lock = Lock()
_cache = CacheClient()


def enabled() -> bool:
    return remote_enabled() or os.getenv('HABIT_LAB_ENABLE_LOCAL_SCOUT_COACH') == '1'


def _store(value: dict) -> str:
    key = uuid4().hex
    if remote_enabled() and _cache.redis_enabled:
        _cache.set_json(f'scout-coach:v1:{key}', value, ttl_sec=_TTL)
        if _cache.redis_enabled:
            return key
    now = time.monotonic()
    with _lock:
        while _contexts and (len(_contexts) >= 128 or next(iter(_contexts.values()))[0] <= now):
            _contexts.popitem(last=False)
        _contexts[key] = (now + _TTL, value)
    return key


def _load(key: str | None) -> dict:
    if key is None or not re.fullmatch(r'[0-9a-f]{32}', key):
        return {}
    if remote_enabled() and _cache.redis_enabled:
        value = _cache.get_json(f'scout-coach:v1:{key}')
        if value is not None:
            return value
    with _lock:
        item = _contexts.get(key)
        return item[1] if item and item[0] > time.monotonic() else {}


def edit_lineup(request: ScoutSquadEditRequest) -> dict:
    state = _load(request.conversation).get('squad_builder')
    if not state or not state.get('board'):
        raise ValueError('스쿼드 편집 시간이 만료됐어요. 선발 조합을 다시 불러와 주세요.')
    result, updated = edit_squad(state, request)
    if updated:
        result['conversation'] = _store({'squad_builder': updated})
    return result


def remember_analysis(payload: dict) -> str | None:
    coaching = payload.get('coaching') or {}
    feed = coaching.get('squad_feed') or {}
    ranker = payload.get('ranker_coaching') or {}
    if not coaching and not ranker and not payload.get('play_style'):
        return None
    snapshot = (feed.get('snapshot') or {}) if feed.get('author_status') == feed.get('mode_status') == 'matched' else {}
    feed_id = snapshot.get('feed_id')
    records, players = {}, []
    for player in coaching.get('players', []):
        measurements = sorted(player.get('measurements', []), key=_measurement_priority)
        metrics = {m['metric']: {**{k: m[k] for k in ('label', 'success', 'trials', 'value')},
                                 'trend': (m.get('comparison') or {}).get('status'),
                                 'matches': m.get('observed_matches')}
                   for m in measurements
                   if m['status'] == 'sufficient' and m['trials'] and m['value'] is not None}
        if metrics:
            records[f"{player['sp_id']}:{player['sp_grade']}:{player['position_name']}"] = metrics
            players.append({'sp_id': player['sp_id'], 'grade': player['sp_grade'], 'position': player['position_name'],
                            'name': player.get('player_name', '선수'), 'appearances': player.get('appearances', 0), 'metrics': metrics})
    ranker = {key: ranker[key] for key in ('strengths', 'weaknesses', 'advice', 'by_group', 'ranker_count', 'record_count', 'note') if key in ranker}
    benchmark = payload.get('ranker_benchmark') or {}
    formation = parse_formation(snapshot.get('formation') or '') if feed_id else None
    return _store({'feed_id': feed_id, 'formation': formation, 'records': records, 'players': players, 'ranker': ranker,
                   'play_style': payload.get('play_style'),
                   'crossing_settings': crossing_feed_settings(snapshot),
                   'trends': payload.get('match_trends'), 'own_groups': (payload.get('comparison_metrics') or {}).get('all'),
                   'ranker_groups': benchmark.get('groups') if benchmark.get('status') == 'available' else None})


def _measurement_priority(item: dict) -> tuple[bool, float]:
    comparison = item.get('comparison') or {}
    lower = comparison.get('status') == 'lower'
    return not lower, (comparison.get('gap_pp') or 0) if lower else 0


def recommendation_context(feed_id: str, sp_id: int, position: str, budget: int | None, priority: str, keep_feature: bool,
                           analysis_key: str | None, allow_higher_grade: bool = True, max_grade: int | None = None) -> dict:
    return _recommend({'feed_id': feed_id, 'sp_id': sp_id, 'position': position, 'budget': budget, 'priority': priority,
                       'keep_feature': keep_feature, 'required_trait': None, 'analysis_key': analysis_key,
                       'allow_higher_grade': allow_higher_grade, **({'max_grade': max_grade} if max_grade else {})})


def _recommend(settings: dict) -> dict:
    result = recommend_replacements(**{k: v for k, v in settings.items() if k != 'analysis_key'})
    return {**result, 'coach_context': _store({'settings': settings, 'result': result}),
            'budget_eok': str(settings['budget'] // _EOK) if settings['budget'] is not None else None, 'keep_feature': settings['keep_feature'],
            'required_trait': trait_name(settings['required_trait']) if settings['required_trait'] else None}


def _ask_model(message: str, candidates: list[dict], notices: list[dict], plans: list[dict],
               *, remote: bool | None = None) -> tuple[dict, dict]:
    choices = list(range(len(candidates) + 1))
    schema = {'type': 'object', 'properties': {
        'intent': {'type': 'string', 'enum': ['explain', 'change', 'patch', 'lineup', 'attack_compare', 'card_compare', 'upgrade', 'review', 'unknown']},
        'candidate': {'type': 'integer', 'enum': choices},
        'emphasis': {'type': 'string', 'enum': ['stats', 'price', 'traits']},
        'focus': {'type': 'string', 'enum': ['auto', 'value', *FOCUS_STATS]},
        'review_metric': {'type': 'string', 'enum': ['auto', *(plan['metric_id'] for plan in plans)]},
    }, 'required': ['intent', 'candidate', 'emphasis', 'focus', 'review_metric'], 'additionalProperties': False}
    candidate_list = ', '.join(f"{i}번 {card['ability']['name']}" for i, card in enumerate(candidates, 1)) or '없음'
    references = ' '.join(f"{notice['trait']}: {notice['summary']}" for notice in notices)
    plan_labels = ', '.join(f"{plan['metric_id']}={plan['title']}" for plan in plans) or '없음'
    system = ('FC 온라인 스쿼드 코치다. 사용자 질문을 읽고 설명 없이 JSON 객체 하나만 출력한다. '
              '정확한 출력 형식은 {"intent":"unknown","candidate":0,"emphasis":"stats","focus":"auto","review_metric":"auto"} 이다. '
              'explain은 현재 후보의 추천 이유, 시세, 장단점을 묻는 질문이다. '
              'change는 예산, 팀컬러, 필수 특성을 지정해 다시 선수를 찾는 요청이다. '
              'lineup은 포메이션, 여러 자리, 스쿼드 차원의 특성이나 적용 팀컬러를 묻는 질문이다. '
              'attack_compare는 지원 포메이션의 공격진을 예산과 팀컬러 조건에 맞춰 새로 짜달라는 요청이다. '
              'card_compare는 두 선수·시즌·강화 카드를 비교하는 요청, upgrade는 내 선발 한 자리 보강, review는 내 경기 랭커 대비 분석이다. '
              'patch는 특성 효과나 패치를 확인하는 질문이다. 관련 없는 요청은 unknown이다. '
              'candidate는 사용자가 가리킨 후보의 번호다. 지목한 후보가 없으면 0이다. '
              'emphasis는 먼저 설명할 항목으로 능력치는 stats, 시세는 price, 특성은 traits다. 기본은 stats다. '
              'focus는 카드 비교의 경기 역할이다. 침투 pace, 골결 finish, 볼 운반 control, 측면 크로스 cross, 패스 pass, 수비 defence, 선방 keeper, 가성비 value, 특별한 조건 없으면 auto. '
              'review_metric은 선택한 플레이 제안의 지표 코드다. 사용자가 지표를 특정하지 않으면 auto. '
              '예시: "2번을 왜 골랐어?" → explain, 2, stats. '
              '"스피드스터 있는 선수만 다시 부탁해" → change, 0, traits. '
              '"프랑스 4-2-2-2 공격진 10강으로 500억 안에서 짜줘" → attack_compare, 0, traits. '
              '"두심에 패치 들어갔어?" → patch, 0, traits. '
              '"모먼트 반바 금카랑 26FSL 반바 10카 고민" → card_compare, 0, stats. '
              '"내 볼란치 30억 업글할 만한 거" → upgrade, 0, stats. '
              '"스스두심"은 스피드스터와 2개의 심장이다. "뭐 씀", "택1", "둘 중 고민"도 선택을 묻는 표현이다. '
              '축약어가 있어도 질문의 대상부터 구분한다. 훈련코치 조합은 선수 카드 비교가 아니며, 전체 스쿼드와 공격진을 구분한다. '
              '이전 대화를 추측해 채우지 않는다. 질문에 해석할 근거가 없으면 unknown이다. '
              f'현재 후보: {candidate_list}. 확인된 공식 공지: {references}. 가능한 플레이 제안: {plan_labels}.')
    messages = [{'role': 'system', 'content': system}, {'role': 'user', 'content': message}]
    return infer(messages, schema, remote=remote_enabled() if remote is None else remote)


def _classify(message: str, candidates: list[dict], traits: set[int], plans: list[dict]) -> tuple[dict, dict]:
    candidate_traits = {t['code'] for card in candidates for t in card['relevant_traits']}
    notices = patch_notices(message, traits) or retrieve_notices(candidate_traits if not traits else set())
    return _ask_model(message, candidates, notices[:3], plans)


def _preferred_emphasis(message: str) -> str:
    text = normalized(message)
    if any(term in text for term in ('시세', '가성비', '가격', '저렴')):
        return 'price'
    if any(term in text for term in ('특성', '장착')):
        return 'traits'
    return 'stats'


def _changed_settings(settings: dict, message: str, traits: set[int]) -> tuple[dict, str | None]:
    text = normalized(message)
    budget = parse_budget(message)
    if (('예산' in text or '이하' in text or '미만' in text or 'BP' in message.upper()) and budget is None
            and not re.search(r'예산(?:은|도)?(?:그대로|유지)', text)):
        return {}, '예산을 1,000억 또는 1조 500억처럼 적어주세요.'
    if '미만' in text or re.search(r'\d+\s*(?:조|억)\s*(?:이상|부터|에서)', message):
        return {}, '구매 예산의 상한을 “1,000억 이하”처럼 알려주세요.'
    higher_grade = grade_policy(message)
    gold_team = prefers_gold_grades(message)
    if re.search(r'급여|약발|주발|몸무게|포지션|키\s*(?:는|가|\d)', message) or ('강화' in text and higher_grade is None and not gold_team):
        return {}, '채팅에서 바꿀 수 있는 조건은 구매 예산, 같은 강화 또는 상위 강화, 특성 팀컬러, 필수 금색 특성입니다.'
    changes = {}
    if higher_grade is not None:
        changes['allow_higher_grade'] = higher_grade
        if settings.get('allow_11_fallback'):
            changes['allow_11_fallback'] = False
        if settings.get('max_grade') is not None:
            changes['max_grade'] = 11 if higher_grade else None
    elif gold_team:
        changes.update(max_grade=10, allow_11_fallback=True)
    if budget is not None:
        changes['budget'] = budget
    allow_feature = re.search(r'(?:팀컬러|팀캐미).{0,10}(?:허용|포기|빼|풀|깨|안돼도|안해도|상관없|없어도|유지하지않|유지하지말)', text)
    keep_feature = re.search(r'(?:팀컬러|팀캐미).{0,8}(?:유지|유지만|지켜|살려|그대로)', text)
    if allow_feature:
        if '소속' in text:
            return {}, '소속 팀컬러는 유지합니다. 특성 팀컬러의 변경만 허용할 수 있습니다.'
        changes['keep_feature'] = False
    elif keep_feature:
        changes['keep_feature'] = True
    if re.search(r'(?:필수(?:금색)?특성|특성조건).{0,6}(?:해제|취소|없애|빼|초기화|상관없)', text):
        changes['required_trait'] = None
    elif len(traits) == 1:
        code = next(iter(traits))
        names = [alias for alias in (normalized(trait_name(code)), '두심' if code == 55 else '', '스스' if code == 63 else '') if alias]
        if any(re.search(re.escape(name) + r'.{0,5}(?:없이|없는|제외|빼고|말고|빼줘|필요없)', text) for name in names):
            return {}, '특성 제외 조건은 아직 지원하지 않습니다. “필수 특성 해제”로 기존 조건을 풀 수 있습니다.'
        changes['required_trait'] = code
    elif len(traits) > 1:
        return {}, '필수 금색 특성은 한 번에 하나만 선택할 수 있습니다.'
    if not changes or all(settings.get(key, True if key == 'allow_higher_grade' else None) == value for key, value in changes.items()):
        return {}, '바꿀 조건을 알려주세요. 예를 들어 “예산 1,000억 이하, 특성 팀컬러 변경 허용”으로 입력할 수 있습니다.'
    return {**settings, **changes}, None


def _record(settings: dict, grade: int) -> dict | None:
    analysis = _load(settings['analysis_key'])
    if analysis.get('feed_id') != settings['feed_id']:
        return None
    metrics = analysis.get('records', {}).get(f"{settings['sp_id']}:{grade}:{settings['position']}", {})
    return next((value for metric, value in metrics.items() if METRIC_PRIORITIES.get(metric) == settings['priority']), None)


def _candidate_number(message: str, candidates: list[dict]) -> int:
    if number := re.search(r'(?<!\d)(\d{1,2})\s*번(?!째\s*경기)', message):
        return int(number[1])
    text = normalized(message)
    for i, card in enumerate(candidates, 1):
        if normalized(card['ability']['name']) in text:
            return i
    return next((i for i, key in enumerate(('첫', '두', '세'), 1)
                 if re.search(f'{key}(?:번)?째', text)), 0)


def _clear_intent(message: str, number: int) -> str | None:
    text = normalized(message)
    upgrade = upgrade_question(message)
    new_attack = (parse_formation(message) or re.search(r'공격진|전방', text)) and re.search(r'추천|짜줘|구성해|예산|\d+(?:억|조)', text)
    explicit_comparison = re.search(r'\bvs\b|비교|중\s*(?:에(?:서)?\s*)?(?:뭐|누구|어느|어떤)', message, re.I)
    ranker_versus = re.search(r'\bvs\s*랭커|랭커\s*vs\b', message, re.I)
    if re.search(r'공격진|전방', text) and (new_attack and re.search(r'짜줘|구성해|예산|\d+(?:억|조)', text)
                                         or explicit_comparison and mentions_common_team(message)):
        return 'attack_compare'
    if not upgrade and team_color_question(message) and (mentions_common_team(message) or not comparison_question(message)):
        return 'attack_compare'
    if not upgrade and not new_attack and trait_addition_question(message, mentioned_traits(message)):
        return 'trait_advice'
    if uses_versus(message) and not ranker_versus:
        return 'card_compare'
    if crossing_tactic_question(message):
        return 'crossing_tactics'
    if tactic_question(message):
        return 'tactics'
    if re.search(r'추천(?:한)?이유|왜(?:이|추천|골랐|좋은)|장단점', text) and (number or '후보' in text):
        return 'explain'
    if re.search(r'종합코칭|맞춤코칭|내경기강점|내경기보완점|플레이제안', text):
        return 'review'
    if ranker_versus or re.search(r'랭커비교|랭커평균|랭커랑|랭커와|랭커보다|랭커에비해|랭커기준', text) or (
            '랭커대비' in text and re.search(r'패스|슈팅|수비|드리블|경합|운영|승률|실점|득점', text)):
        return 'ranker_insight'
    if re.search(r'최근경기추이|경기추이|기준경기|기록전후|전후비교', text) or (
            re.search(r'최근경기|최근기록|최근에|초반보다|예전보다', text)
            and re.search(r'바뀌|좋아|떨어|변했|어때|올랐|줄었|늘었', text)):
        return 'trend_insight'
    if '랭커대비' in text:
        return 'review'
    if comparison_question(message) and (not upgrade or explicit_comparison):
        return 'card_compare'
    if not upgrade and (attacker_request(message) or personal_request(message) and '공격수' in text):
        return 'attacker'
    other_colors = re.search(r'(?:다른|새로운|타팀|새)(?:팀컬러|팀캐미|스쿼드)', text)
    attack_scope = re.search(r'공격진|전방|위[쪽에]?[34]명', text) or parse_formation(message)
    if attack_scope and (other_colors or re.search(r'비교|추천|짜줘|구성해|\d+(?:억|조)', text)):
        return 'attack_compare'
    if upgrade:
        return 'upgrade'
    if re.search(r'(?:8|9|10|11)강|금카|백금', text) and re.search(r'특성.{0,8}(?:장착|추가|몇개|슬롯)|몇개.{0,6}특성', text):
        return 'trait_slots'
    if lineup_question(message):
        return 'lineup'
    if re.search(r'(?:다시|재)(?:추천|검색|조회|찾)|(?:선수|카드|후보)(?:만)?(?:으로)?(?:추천|찾아)', text):
        return 'change'
    if re.search(r'패치|업데이트|정기점검|(?:오늘|최근|이번|금일)점검|점검(?:내용|변경|공지)|어떻게바뀌었|발동조건|무슨효과', text) or (
            re.search(r'너프|버프|상향|하향', text) and mentioned_traits(message)):
        return 'patch'
    if number or re.search(r'추천(?:한)?이유|왜(?:이|추천|골랐|좋은)|장단점', text):
        return 'explain'
    return None


def _explanation(candidate: dict, settings: dict, emphasis: str) -> str:
    price = int(candidate['price']['bp'])
    price_text = f'데이터센터 시세는 {format_bp(price)}입니다.'
    if settings.get('budget') is not None:
        price_text = f'데이터센터 시세 {format_bp(price)}로 구매 예산 이내입니다.'
    price_text += f" 급여 차이는 {candidate['salary_delta']:+d}입니다."
    deltas = sorted(candidate['focus_stats'], key=lambda row: -row['delta'])
    upgrades = [f"{row['label']} {row['current']} → {row['candidate']} ({row['delta']:+d})" for row in deltas if row['delta'] > 0]
    downs = [row for row in deltas if row['delta'] < 0] or candidate['tradeoffs']
    stats_text = f"교체 시 {', '.join(upgrades[:3])}입니다." if upgrades else '보강 능력치 합계는 같고 현재 카드에 없는 관련 특성이 있습니다.'
    if downs:
        row = downs[0]
        stats_text += f" {row['label']} {row['current']} → {row['candidate']} ({abs(row['delta'])}점 감소)."
    traits = ', '.join(t['label'] for t in candidate['relevant_traits'])
    trait_intro = '대체 특성은' if candidate.get('trait_alternative') else '관련 금색 특성은'
    sections = {'stats': stats_text, 'price': price_text, 'traits': f'{trait_intro} {traits}입니다.' if traits else ''}
    record = _record(settings, candidate.get('base_grade', candidate['grade']))
    match_text = (f"내 경기의 {settings['position']} {record['label']}은 "
                  f"{record['success']:g}/{record['trials']:g}회 ({record['value']:.1%})였습니다." if record else '')
    return '\n\n'.join(text for text in [f"{candidate['ability']['name']} 추천 근거", sections.pop(emphasis),
                                         *sections.values(), match_text] if text)


def _empty_recommendation(result: dict, grades: str | None = None) -> str:
    if result.get('missing_prices'):
        return '조건에 맞을 수 있는 카드의 시세를 확인하지 못했어요. 잠시 후 같은 조건으로 다시 조회해주세요.'
    if result.get('search_partial'):
        return '일부 카드 정보가 누락돼 조건에 맞는 선수가 있는지 확인하지 못했어요. 잠시 후 다시 조회해주세요.'
    if result.get('keep_feature'):
        return '특성 팀컬러를 유지하는 후보가 없어요. 변경을 허용하면 같은 예산과 강화 범위로 다시 찾을 수 있어요.'
    return f"{grades + ' 검색에서 ' if grades else ''}현재 조건에 맞는 교체 후보를 찾지 못했어요."


def _comparison_followup(message: str, session: dict) -> tuple[str | None, list, str | None]:
    previous = session.get('group_comparison') or {}
    rows = previous.get('cards') or [[card] for card in session.get('compare_refs', [])]
    names = [card[2] for group in rows for card in group]
    style = message if rows and followup_style(message, names) else None
    return style, rows, previous.get('style') or session.get('compare_style')


def _current_pair_options(message: str) -> tuple[list[list[Candidate]], None] | None:
    if not (pair := current_pair_request(message)):
        return None
    fixed, role, current = pair
    alternatives = [current] if current else []
    excluded = {card % 1_000_000 for candidate in [fixed, *alternatives] for card in candidate.ids}
    recommendation = position_scout(message, requested_position=role, excluded_players=excluded) or {}
    for card in recommendation.get('attacker_recommendation', {}).get('cards', []):
        alternatives.append(Candidate(card['name'], (card['sp_id'],), card['grade'], True, role))
    return ([[fixed, candidate] for candidate in alternatives], None) if alternatives else None


def answer(feed_id: str | None, context_key: str | None, message: str, conversation_key: str | None = None,
           analysis_key: str | None = None, *, observation: Observation | None = None,
           tracking_id: str | None = None, supports_unbudgeted_attack: bool = True) -> dict:
    observation = observation or Observation()
    message, new_topic = split_new_topic(message)
    message = normalize_card_grades(normalize_question(message))
    base = {'model': model_name(), 'timings_ms': {}, 'sources': [], 'conversation': None}
    if event := maintenance_event_answer(message):
        observation.intent = 'game_guide'
        return {**base, **event}
    if coupon := coupon_answer(message):
        observation.intent = 'shop'
        return {**base, **coupon}
    session = {} if new_topic else _load(conversation_key)
    from app.services.scout_player_questions import carry_named_grade
    message = carry_named_grade(message, session.get('named_card_question') or session.get('market_watch', {}).get('question'))
    analysis_key = analysis_key or session.get('analysis_key')
    message = guide_followup(message, session.get('guide_topic'))
    if (reward_question := session.get('shop', {}).get('reward_question')) and re.fullmatch(
            r'(?:SSS|SS|S|A|B)\s*(?:보상|등급)?[.!?]?', message, re.I):
        message = f'{reward_question} {message}'
    shop = shop_question(message)
    best_followup = conversation_key and not new_topic and shop_best_followup(message)
    budget_followup = conversation_key and not new_topic and shop_budget_followup(message)
    target_followup = conversation_key and not new_topic and shop_target_followup(message)
    if shop or (conversation_key and not new_topic and (reports_purchase(message) or target_followup
                                                         or best_followup or budget_followup)):
        previous_shop = session.get('shop')
        if shop or (previous_shop and (reports_purchase(message) or previous_shop.get('target_bp')
                                       or previous_shop.get('budget') and target_followup
                                       or best_followup and previous_shop.get('budget_best')
                                       or budget_followup and previous_shop.get('pending_exchange_cost'))):
            observation.intent = 'shop'
            reply = shop_answer(message, previous=previous_shop) if previous_shop else shop_answer(message)
            status = (reply.get('shop_comparison') or {}).get('status')
            if status in ('maintenance', 'unavailable'):
                observation.outcome = 'error'
            elif status in ('no_products', 'no_topup'):
                observation.outcome = 'no_result'
            elif reply.pop('_needs_budget', False):
                observation.outcome = 'clarification'
            carried_shop = previous_shop if not (previous_shop or {}).get('reward_question') else None
            if shop_context := reply.pop('shop_context', carried_shop):
                reply['conversation'] = _store({'shop': shop_context})
            return {**base, **reply}
    if evo := evo_exchange_advice(message, followup=bool(session.get('evo_exchange'))):
        observation.intent = 'game_guide'
        return {**base, **evo, 'conversation': _store({'evo_exchange': True})}
    if currency := currency_answer(message):
        observation.intent = 'shop'
        return {**base, **currency}
    if announcement := gameplay_announcement(message):
        observation.intent = 'patch'
        return {**base, **announcement}
    if re.search(r'감독\s*모드|감모', message):
        observation.intent = 'game_guide'
        return {**base, 'answer': '감독모드는 아직 검증된 전술·스쿼드 자료를 확보하지 못했어요. '
                                '현재 추천에 쓰는 공식경기 1대1 자료로 감독모드의 성능이나 슈퍼챔피언스 달성을 판단하기는 어려워요. '
                                '선수 능력치·시세를 비교하거나 공식경기 1대1 스쿼드를 구성하는 질문은 도와드릴 수 있어요.'}
    if topic := personal_topic(message):
        observation.intent = 'personal_advice'
        profile = _load(analysis_key or session.get('analysis_key'))
        if feed_id and profile.get('feed_id') not in (None, feed_id):
            profile = {}
        if not profile.get('formation') and feed_id:
            try:
                snapshot = get_public_feed(feed_id)
                profile = {**profile, 'formation': parse_formation(snapshot.get('formation') or '')}
            except SquadFeedError:
                pass
        result = personal_advice(topic, profile, message, session.get('tactic_formation'), session.get('tactic_style'))
        style = result.pop('_tactic_style', None)
        formation = (result.get('coach_tactics') or {}).get('formation')
        if not formation and topic != 'overview':
            observation.outcome = 'clarification'
        return {**base, **result, 'conversation': _store({'tactic_formation': formation, 'tactic_style': style,
                'analysis_key': analysis_key or session.get('analysis_key')})}
    if training := training_request(message, session.get('training_coach')):
        observation.intent = 'training'
        if training.get('clarify_topic') or not training['position']:
            observation.outcome = 'clarification'
        snapshot = None
        if training['personal'] and training['position']:
            profile = _load(analysis_key or session.get('analysis_key'))
            if feed_id and profile.get('feed_id') not in (None, feed_id):
                profile = {}
            if not training.get('focus'):
                style = style_context(profile, message)[0]
                training['focus'] = {'패스 연결': 'pass', '침투 전개': 'run', '역습 전개': 'run',
                                     '측면 크로스·헤딩': 'cross', '수비 안정': 'defence'}.get(style)
        if training['personal'] and training['position'] and feed_id:
            try:
                snapshot = get_public_feed(feed_id)
            except SquadFeedError:
                snapshot = {}
        result = {**base, **training_answer(training, snapshot)}
        if not training.get('clarify_topic'):
            result['conversation'] = _store({'training_coach': training, 'analysis_key': analysis_key or session.get('analysis_key')})
        return result
    if trait_help := trait_question_answer(message):
        observation.intent = 'trait_advice'
        return {**base, **trait_help}
    if settings := market_watch(message, session.get('market_watch')):
        observation.intent = 'card_compare'
        result = market_watch_answer(settings)
        if result.get('needs_card_details'):
            observation.outcome = 'clarification'
        return {**base, **result, 'conversation': _store({'market_watch': settings})}
    prior_market = session.get('market_question')
    price = card_market_answer(message, previous=prior_market) if prior_market else card_market_answer(message)
    if price:
        observation.intent = 'card_compare'
        if market_question := price.pop('_market_question', None):
            observation.outcome = 'clarification'
            return {**base, **price, 'conversation': _store({'market_question': market_question})}
        return {**base, **price}
    if card := card_role_answer(message):
        observation.intent = 'card_compare'
        return {**base, **card, 'conversation': _store({'named_card_question': message})}
    if session.get('squad_builder') and re.search(r'반영|포함|적용|계산', message) and re.search(
            r'팀[캐케]미|팀컬러|강화|능력치|오버롤|OVR', message, re.I) and not re.search(r'짜줘|맞춰줘', message):
        observation.intent = 'squad_explanation'
        return {**base, 'conversation': conversation_key,
                'answer': '방금 추천한 스쿼드는 카드의 기본 능력치에 강화 단계별 증가분을 반영했어요. '
                '팀컬러는 해당 소속 선수인지 확인했지만, 소속·강화·특성 팀컬러의 능력치 효과와 적응도는 더하지 않았어요. '
                '따라서 화면의 OVR·세부 능력치는 강화가 적용된 기본 수치이며, 인게임 최종 수치와는 차이가 있어요.'}
    explicit_squad = re.search(r'짜\s*(?:줘|달|주)|맞춰\s*줘|스쿼드\s*구성|선발\s*11|11\s*명', message)
    if not explicit_squad and (fit := fit_reply(message, session.get('fit_preferences'))):
        result, state = fit
        observation.intent = 'attack_compare' if state.get('teams_mode') else 'attacker'
        return {**base, **result, 'conversation': _store({'fit_preferences': state})}
    squad_profile = _load(analysis_key) if analysis_key and re.search(r'내\s*(?:경기|플레이|스타일|기록)', message) else {}
    if feed_id and squad_profile.get('feed_id') not in (None, feed_id):
        squad_profile = {}
    if selection := squad_reply(message, session.get('squad_builder'), squad_profile):
        result, state, outcome = selection
        observation.intent, observation.outcome = 'squad_builder', outcome
        return {**base, **result, 'conversation': _store({'squad_builder': state})}
    if not uses_versus(message) and (settings := ovr_request(message, session.get('ovr_request'))):
        observation.intent = 'attacker'
        feed = get_public_feed(feed_id) if feed_id and settings.get('scope') == 'feed' and not settings.get('error') else None
        result, clarify = ovr_answer(settings, feed)
        if clarify:
            observation.outcome = 'clarification'
        return {**base, **result, 'conversation': _store({'ovr_request': settings})}
    if season_upgrade_request(message) and not uses_versus(message):
        observation.intent = 'upgrade'
        result, clarify = season_upgrade_answer(message)
        if clarify:
            observation.outcome = 'clarification'
        return {**base, **result}
    if trait_help := defensive_trait_advice(message):
        observation.intent = 'trait_advice'
        return {**base, **trait_help}
    if style_request := tactic_style_request(message):
        formation, style = style_request
        if not formation and conversation_key and not new_topic:
            formation = session.get('tactic_formation')
        if formation:
            message = f'{formation} {style} 전술 추천'
    if guide := guide_answer(message):
        observation.intent = 'game_guide'
        topic = training_guide_topic(message)
        return {**base, **guide, **({'conversation': _store({'guide_topic': topic})} if topic else {})}
    if formation_comparison := compare_formations(message):
        observation.intent = 'tactics'
        return {**base, 'answer': formation_comparison}
    compare_style, previous_groups, previous_style = _comparison_followup(message, session)
    previous_comparison = session.get('group_comparison') or {}
    prior_groups = saved_groups(previous_groups)
    fixed_request = fixed_pair_request(message, saved_groups(previous_groups)) or _current_pair_options(message)
    group_request = fixed_request or (request_groups(message) if not compare_style else None)
    edited = None if shared_grade_followup(message, has_comparison=bool(session.get('compare_cards'))) else comparison_edit(
        message, prior_groups, fixed_partner=previous_comparison.get('fixed_partner', False))
    if not group_request and edited:
        group_request = edited, None
    added = extra_candidate(message) if previous_groups and not group_request and not compare_style else []
    if group_request or (compare_style and previous_comparison) or added:
        observation.intent = 'card_compare'
        original = message
        if fixed_request and previous_groups:
            earlier = previous_comparison.get('question') or session.get('compare_question', '')
            original = '\n'.join(part for part in dict.fromkeys((message, earlier)) if part)[:1200]
        fixed_partner = bool(fixed_request or (not group_request or edited) and previous_comparison.get('fixed_partner'))
        if group_request:
            groups, note = group_request
            if note:
                observation.outcome = 'clarification'
                return {**base, 'answer': note, 'conversation': conversation_key if session else None,
                        'sources': [{'title': '넥슨 데이터센터 선수 검색',
                                                           'url': 'https://fconline.nexon.com/datacenter'}]}
            linked = bool(prior_groups and any(card.name == prior.name for group in groups for card in group
                                              for old in prior_groups for prior in old))
            if linked:
                groups = remember_groups(groups, prior_groups)
                earlier = previous_comparison.get('question') or session.get('compare_question', '')
                original = comparison_conditions(message, earlier)
        else:
            original = previous_comparison.get('question') or session.get('compare_question', '')
            groups = saved_groups(previous_groups)
            if added:
                size = len(groups[0])
                if fixed_partner and len(added) == 1:
                    additions = [[groups[0][0], added[0]]]
                elif size == 2 and len(added) != 2:
                    observation.outcome = 'clarification'
                    return {**base, 'answer': '추가할 투톱의 두 선수를 함께 알려주세요. “선수 A + 선수 B도 같이 비교해줘”라고 적으면 돼요.',
                            'conversation': conversation_key}
                else:
                    additions = [added] if size == 2 else [[candidate] for candidate in added]
                for group in additions:
                    if group not in groups:
                        groups.append(group)
                if len(groups) > (6 if size == 2 else 5):
                    observation.outcome = 'clarification'
                    return {**base, 'answer': '현재 비교에 후보가 가득 찼어요. 이번에 비교할 후보만 다시 적어주세요.',
                            'conversation': conversation_key}
        style = message if followup_style(message, [candidate.name for group in groups for candidate in group]) else (
            compare_style or previous_style if not group_request or fixed_request or edited or linked else None)
        feed = get_public_feed(feed_id) if feed_id and re.search(r'(?:내|우리|현재)\s*(?:팀|스쿼드|피드)', original) else None
        result, saved = compare_groups(original, groups, feed, style=style, fixed_partner=fixed_partner)
        if not saved:
            observation.outcome = 'no_result'
        return {**base, **result, 'conversation': _store({'group_comparison': {
            'question': original, 'cards': saved, 'style': style, 'fixed_partner': fixed_partner}}) if saved else conversation_key}
    if positional := position_scout(position_followup(message, session.get('position_request'))):
        observation.intent = 'attacker'
        if not positional.get('attacker_recommendation'):
            observation.outcome = 'clarification' if positional.pop('_needs_details', False) else 'no_result'
        if result := positional.get('attacker_recommendation'):
            positional['conversation'] = _store({'position_request': result})
        return {**base, **positional}
    previous_attacker = session.get('attacker_settings')
    if not previous_attacker and (built := session.get('squad_builder', {}).get('settings')):
        previous_attacker = {'budget': built.get('budget'), 'color_ids': [built['color_id']] if built.get('color_id') else [],
                             'grade': built['min_grade'], 'max_grade': built['max_grade']}
    standalone = _clear_intent(message, 0)
    if previous_attacker and standalone is None and re.fullmatch(r'(?:이런|이거|그런|그거)(?:거|것)?(?:도)?(?:해주나|해줘|되나|돼|가능해)(?:요)?', normalized(message)):
        observation.intent = 'attacker'
        return {**base, 'answer': '플레이스타일 지표로도 공격수를 추천할 수 있어요. 분석한 기록에 맞춰 찾고 싶으면 “내 플레이스타일에 어울리는 공격수”라고 물어보세요.',
                'conversation': conversation_key}
    context = {} if new_topic else _load(context_key)
    settings = context.get('settings')
    if settings and settings['feed_id'] != feed_id:
        settings = None
    candidates = context['result']['candidates'] if settings else []
    candidate_context = context_key if settings else None
    number = _candidate_number(message, candidates)
    linked_candidate = candidate_followup(message, standalone, bool(session), number) if settings else None
    if not linked_candidate:
        settings, candidates, number = None, [], 0
    followup = None if linked_candidate else settings_followup(message, standalone, session, feed_id)
    clear_intent = linked_candidate or followup or standalone
    follow_attacker = previous_attacker is not None and (
        standalone is None and (attacker_followup(message) or previous_attacker.get('single_class') and class_followup(message))
        or standalone == 'attacker')
    if follow_attacker and not linked_candidate:
        clear_intent = 'attacker'
    observation.intent = clear_intent or 'other'
    analysis_key = analysis_key or (settings or {}).get('analysis_key')
    profile = _load(analysis_key)
    if feed_id and profile.get('feed_id') not in (None, feed_id):
        profile = {}
    if clear_intent == 'attacker':
        def feed_colors():
            if not feed_id:
                return []
            try:
                return [color['id'] for color in get_public_feed(feed_id).get('team_colors', [])
                        if color['category'] == 'affiliation']
            except SquadFeedError:
                return []

        conditions, result = attacker_answer(message, profile, previous_attacker if follow_attacker else None, feed_colors)
        if not result.get('attacker_recommendation'):
            observation.outcome = 'no_result' if result.pop('_no_result', False) else 'clarification'
        return {**base, **result, 'conversation': _store({'attacker_settings': conditions})}
    plans = review_choices(profile.get('ranker', {}))
    traits = mentioned_traits(message)
    if clear_intent == 'crossing_tactics':
        tactics = crossing_tactics(profile, message)
        return {**base, 'answer': '', 'tactics': tactics, 'conversation': _store({'tactic_formation': tactics['formation'],
                'tactic_style': style_context({}, message)[0], 'analysis_key': analysis_key}),
                'sources': [TACTICS_GUIDE]}
    if clear_intent == 'tactics':
        text, tactics = recommend_tactics(feed_id, profile, message)
        if tactics:
            base['conversation'] = _store({'tactic_formation': tactics['formation'], 'tactic_style': style_context({}, message)[0],
                                           'analysis_key': analysis_key})
        else:
            observation.outcome = 'clarification'
        if tactics and tactics.get('kind') == 'coach_plan':
            return {**base, 'answer': text, 'coach_tactics': tactics, 'sources': [TACTICS_GUIDE]}
        if tactics and tactics.get('kind') == 'formation_plan':
            source = tactics['source']
            return {**base, 'answer': text, 'formation_tactics': tactics,
                    'sources': [{'title': f"공식 경기 전술 원본 · {source['name']} vs {source['opponent']}", 'url': source['image_url']},
                                {'title': 'FSL 선수 기록', 'url': source['url']}]}
        return {**base, 'answer': text, 'tactics': tactics}
    if clear_intent == 'trait_advice':
        return {**base, **advise_trait(message, traits)}
    if clear_intent == 'patch':
        return {**base, **patch_answer(message, traits)}
    if clear_intent in ('ranker_insight', 'trend_insight'):
        result = ranker_insight if clear_intent == 'ranker_insight' else trend_insight
        text, insight = result(profile, message)
        return {**base, 'answer': text, 'insight': insight}
    last_attack = session.get('attack_settings') if followup == 'attack_compare' else None
    last_upgrade = session.get('upgrade_settings') if followup == 'upgrade' else None
    original_comparison = session.get('compare_question')
    saved_cards = session.get('compare_cards')
    grade = shared_grade_followup(message, has_comparison=bool(saved_cards)) if not clear_intent else None
    adjusted_refs = card_grade_followup(message, session.get('compare_refs') or []) if not clear_intent else None
    if clear_intent is None and original_comparison and not saved_cards and (refined := refine_comparison(original_comparison, message)):
        clear_intent, message = 'card_compare', refined
    if grade is not None and not (saved_cards and original_comparison):
        observation.intent, observation.outcome = 'card_compare', 'clarification'
        return {**base, 'answer': '어느 두 카드를 비교할까요? 선수 이름과 시즌을 알려주면 같은 강화 단계로 비교할게요.'}
    style_refs = session.get('compare_refs') if compare_style and original_comparison and not linked_candidate else None
    if not (clear_intent or style_refs or adjusted_refs or grade) and (missing := missing_question_detail(message, has_feed=bool(feed_id))):
        observation.intent, observation.outcome = missing[0], 'clarification'
        return {**base, 'answer': missing[1], 'conversation': conversation_key if session else None}
    if clear_intent is None and not style_refs and not adjusted_refs and ambiguous_followup(message):
        observation.outcome = 'clarification'
        target = ('앞에서 비교한 선수 중 어느 쪽이 궁금한가요? 선수 이름이나 바꿀 기준 하나만 알려주세요.'
                  if previous_groups else '어떤 대상인가요? 보고 싶은 선수나 팀 이름만 알려주세요.')
        return {**base, 'conversation': conversation_key if session else None,
                **({'candidate_context': candidate_context} if candidate_context and not session else {}),
                'answer': target}

    confirmed_cards = None
    if style_refs:
        clear_intent, message = 'card_compare', original_comparison
        confirmed_cards = [(card, level) for card, level, _ in style_refs]
        decision, timings = {'intent': 'card_compare'}, {}
    elif adjusted_refs:
        clear_intent, message = 'card_compare', original_comparison
        confirmed_cards = adjusted_refs
        decision, timings = {'intent': 'card_compare', 'focus': session.get('compare_focus')}, {}
    elif grade is not None:
        clear_intent, message = 'card_compare', original_comparison
        confirmed_cards = [(sp_id, grade) for sp_id in saved_cards]
        decision, timings = {'intent': 'card_compare', 'focus': session.get('compare_focus')}, {}
    elif clear_intent in ('lineup', 'attack_compare', 'trait_slots', 'upgrade', 'card_compare', 'explain', 'change'):
        decision, timings = {'intent': clear_intent, 'emphasis': _preferred_emphasis(message), 'candidate': 0}, {}
    else:
        try:
            decision, timings = _classify(message, candidates, traits, plans)
        except CoachUnavailable as error:
            getLogger(__name__).warning('Scout classifier unavailable: %s; using rule-based clarification', error.reason)
            decision, timings = {'intent': 'review' if clear_intent == 'review' else 'unknown'}, {}
    intent = clear_intent or decision['intent']
    observation.intent = intent
    reply = {**base, 'timings_ms': timings}
    if linked_candidate:
        reply['candidate_context'] = context_key
    if intent == 'card_compare':
        feed = get_public_feed(feed_id) if feed_id else None
        focus = decision.get('focus')
        previous_player = session.get('compare_player')
        if not previous_player and saved_cards and len({sp_id % 1_000_000 for sp_id in saved_cards}) == 1:
            previous_player = saved_cards[0]
        active_style = compare_style if style_refs else previous_style if confirmed_cards else None
        comparison = compare_cards(message, profile, feed, focus, confirmed_cards=confirmed_cards,
                                   **({'style_message': active_style} if active_style else {}),
                                   **({'fallback_sp_id': previous_player} if previous_player and not confirmed_cards else {}))
        cards = comparison.get('card_comparison', {}).get('cards', [])
        if comparison.pop('needs_card_details', False):
            observation.outcome = 'clarification'
        return {**reply, **comparison, 'conversation': _store({'compare_question': message,
                'compare_refs': [[card['sp_id'], card['grade'], card['name']] for card in cards if 'grade' in card and 'name' in card],
                'compare_cards': [card['sp_id'] for card in cards] or (saved_cards if confirmed_cards else None), 'compare_focus': focus,
                'compare_style': active_style,
                **({'compare_player': previous_player} if previous_player and not cards else {})})}
    if intent == 'review':
        handoff = re.search(r'맞춤 코칭(?:의|에서) ‘([^’]+)’(?: 제안이 나온|로 안내한) 이유', message)
        metric = next((plan['metric_id'] for plan in plans if handoff and plan['title'] == handoff[1]), None)
        text, review = (topic_review(profile, handoff[1]) if handoff and not metric
                        else build_review(profile, metric or decision.get('review_metric')))
        if not review:
            observation.outcome = 'clarification'
        return {**reply, 'answer': text, 'review': review}
    if intent == 'upgrade':
        if feed_id is None:
            observation.outcome = 'clarification'
            return {**reply, 'answer': '지금 쓰는 팀의 한 자리를 보강하려면 경기 검색에서 공개 피드를 연결해 주세요. 피드를 연결한 뒤 보강할 자리와 구매 예산을 알려주면, 그 자리의 경기 기록과 팀컬러를 기준으로 찾을 수 있어요.'}
        selection, error = upgrade_settings(get_public_feed(feed_id), message, profile, last_upgrade)
        reply['conversation'] = _store({'feed_id': feed_id, 'upgrade_settings': selection})
        if error:
            observation.outcome = 'clarification'
            return {**reply, 'answer': error}
        settings = {'feed_id': feed_id, 'analysis_key': analysis_key, **selection}
        result = _recommend(settings)
        low, high = result['grade_range']
        grades = f'{low}강' if low == high else f'{low}~{high}강'
        if result['candidates']:
            text = f"{selection['position']} 자리의 {grades} 카드에서 교체 후보 {len(result['candidates'])}명을 찾았어요."
            text += '\n\n' + _explanation(result['candidates'][0], settings, decision['emphasis'])
        else:
            observation.outcome = 'no_result'
            text = _empty_recommendation(result, grades)
        return {**reply, 'answer': text, 'recommendation': result}
    if intent == 'attack_compare':
        if team_color_question(message):
            previous = last_attack
            if previous is None and not (parse_budget(message) or parse_formation(message) or trait_team_question(message)):
                previous = session.get('attack_settings')
            conditions, clarification = attack_settings(message, previous, preferred_formation=profile.get('formation'))
        else:
            conditions, clarification = attack_settings(message, last_attack)
        reply['conversation'] = _store({'attack_settings': conditions})
        if clarification:
            observation.outcome = 'clarification'
            return {**reply, 'answer': clarification}
        text_only = conditions.get('budget') is None and not supports_unbudgeted_attack
        if conditions.get('all_colors') and conditions.get('color_ids') is None:
            search_options = {key: value for key, value in conditions.items() if key != 'all_colors'}
            if tracking_id:
                search_options['tracking_id'] = tracking_id
            search = start_search(**search_options)
            if search.get('status') == 'failed':
                observation.outcome = 'error'
            elif search.get('status') == 'complete' and not search['result']['lineups']:
                observation.outcome = 'no_result'
            if text_only:
                if search['status'] == 'complete':
                    return {**reply, 'answer': chat_attack_summary(search['result'])}
                return {**reply, 'answer': search.get('error') or '팀컬러를 확인하는 중이에요. 잠시 뒤 같은 질문을 보내주세요.'}
            text = ('요청한 팀을 제외하고 공식 소속 팀컬러에서 찾아볼게요.' if conditions.get('excluded_color_ids')
                    else '공식 소속 팀컬러 전체에서 찾아볼게요.')
            if conditions.get('budget') is None:
                text = '조건을 충족하는 팀과 확인된 최저 조합 비용을 찾아볼게요.'
            elif conditions.get('estimated_attack_budget'):
                text = (f"구단가치 {format_bp(conditions['squad_budget'])} 중 "
                        f"{conditions['formation']} 공격진 예산을 {format_bp(conditions['budget'])}로 잡았어요. {text}")
            elif conditions['formation'] == WING_PAIR_SCOPE:
                text = f"양쪽 윙 합산 {format_bp(conditions['budget'])} 기준으로 {text}"
            elif conditions.get('slot_traits'):
                text = f"지정한 {len(conditions['slot_traits'])}자리의 특성과 합산 {format_bp(conditions['budget'])} 기준으로 {text}"
            return {**reply, 'answer': text, 'attack_search': search}
        attack = recommend_attack(**conditions)
        if not attack['lineups']:
            observation.outcome = 'no_result'
        description = chat_attack_summary(attack)
        if re.search(r'급여.{0,8}(?:\d|이하|한도)', message):
            description = '공격진 조합은 예산으로 검색해요. 급여는 비교 결과에서 참고할 수 있습니다.\n\n' + description
        return {**reply, 'answer': description, **({} if text_only else {'attack': attack})}
    if intent == 'trait_slots':
        return {**reply, 'answer': '8강 이상 공격수는 강화로 신규 특성 한 개를 추가로 장착할 수 있어요. 11강 이상에서 제공되는 집중 훈련은 별도 혜택입니다.'}
    if intent == 'lineup':
        if feed_id is None:
            observation.outcome = 'clarification'
            return {**reply, 'answer': '내 스쿼드의 특성이나 팀컬러는 경기 검색에서 공개 피드를 연결하고 분석하면 확인할 수 있어요. 새 공격진은 포메이션과 예산을 알려주면 추천할 수 있어요.'}
        description, sources = describe_lineup(get_public_feed(feed_id), message, traits)
        return {**reply, 'answer': description, 'sources': sources}
    if intent == 'change':
        if not settings:
            observation.outcome = 'clarification'
            return {**reply, 'answer': '한 자리를 다시 추천하려면 스쿼드 보강에서 후보를 찾고 카드의 “COACH톡에 묻기”를 눌러주세요. 새 공격진을 원하면 포메이션과 예산을 알려주세요.'}
        changed, error = _changed_settings(settings, message, traits)
        if error:
            observation.outcome = 'clarification'
            return {**reply, 'answer': error}
        result = _recommend(changed)
        if not result['candidates']:
            observation.outcome = 'no_result'
        text = (f"교체 후보 {len(result['candidates'])}명을 찾았어요." if result['candidates'] else _empty_recommendation(result))
        return {**reply, 'answer': text,
                'sources': retrieve_notices({changed['required_trait']}) if changed['required_trait'] else [],
                'recommendation': result}
    if intent == 'patch':
        return {**reply, **patch_answer(message, traits)}
    if intent == 'explain':
        if not candidates:
            observation.outcome = 'no_result' if settings else 'clarification'
            return {**reply, 'answer': ('현재 조건에 맞는 후보가 없습니다. 예산이나 특성 팀컬러 조건을 바꿔볼 수 있어요.'
                                        if settings else '스쿼드 보강에서 교체 후보를 찾고 카드의 “COACH톡에 묻기”를 누르면 해당 선수의 추천 근거를 확인할 수 있어요.')}
        index = (number or decision['candidate']) if clear_intent == 'explain' else 0
        if not index:
            if clear_intent == 'explain' and len(candidates) == 1:
                index = 1
            elif clear_intent == 'explain':
                observation.outcome = 'clarification'
                return {**reply, 'answer': '어떤 후보가 궁금한가요? 선수 이름이나 후보 번호를 알려주세요.'}
            else:
                observation.outcome = 'clarification'
                return {**reply, 'answer': '어떤 선수나 스쿼드 구성이 궁금한지 알려주세요. 예를 들어 “1번 후보 추천 이유”나 “현재 공격진의 스피드스터와 팀컬러”를 물어볼 수 있어요.'}
        if index > len(candidates):
            observation.outcome = 'clarification'
            return {**reply, 'answer': f"현재 후보는 {len(candidates)}명입니다. 화면에 있는 후보 번호로 골라주세요."}
        candidate = candidates[index - 1]
        codes = {t['code'] for t in candidate['relevant_traits']}
        sources = retrieve_notices(codes & traits if traits else codes)[:2]
        return {**reply, 'answer': _explanation(candidate, settings, decision['emphasis']), 'sources': sources,
                **({'conversation': _store({'compare_player': sp_id})} if (sp_id := candidate.get('sp_id')) else {})}
    observation.outcome = 'clarification'
    from app.services.scout_player_questions import player_question_clarification
    return {**reply, 'answer': player_question_clarification(message) or '확인할 선수나 팀의 이름과, 가장 궁금한 점 한 가지만 알려주세요.',
            'conversation': conversation_key if session else None}
