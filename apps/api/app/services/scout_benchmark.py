import os

from app.services.scout_coach import _ask_model
from app.services.scout_inference import model_name


CASES = (
    ('특성까지 고려하면 2번 후보를 고른 이유가 뭐예요?', 'explain', 2),
    ('예산은 500억까지 쓰고 스피드스터 있는 선수로 다시 찾아줘', 'change', None),
    ('26FSL 호돈과 UC 카카가 둘 다 10강이면 마무리에서 누가 나아?', 'card_compare', None),
    ('프랑스 4-2-2-2 공격진을 500억으로 새로 짜줘', 'attack_compare', None),
    ('내 최근 기록에서 랭커랑 비교해 슈팅의 보완점이 뭐야?', 'review', None),
)
_CANDIDATES = [{'ability': {'name': name}} for name in ('가상후보 A', '가상후보 B', '가상후보 C')]
_NOTICES = [{'trait': '스피드스터', 'summary': '스프린트 상황에서 가속에 관여하는 특성'}]
_PLANS = [{'metric_id': 'shot_conversion', 'title': '득점 전환율'}]


def run_case(index: int) -> dict:
    message, intent, candidate = CASES[index]
    remote = os.getenv('VERCEL') == '1' or os.getenv('HABIT_LAB_SCOUT_BENCHMARK_LOCAL') != '1'
    decision, timings = _ask_model(message, _CANDIDATES, _NOTICES, _PLANS, remote=remote)
    return {
        'model': model_name(remote=remote),
        'timings_ms': timings,
        'matches_expected': decision['intent'] == intent and (candidate is None or decision['candidate'] == candidate),
    }
