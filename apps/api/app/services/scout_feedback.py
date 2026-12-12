from dataclasses import dataclass
import os
import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field
import requests


FEEDBACK_PATH = '/internal/coach-feedback'
QUESTION_DAYS = 7
COUNT_DAYS = 30

Category = Literal['player_comparison', 'player_recommendation', 'team_color', 'squad',
                   'tactics', 'training', 'shop', 'patch', 'match_analysis', 'game_guide', 'other']
Outcome = Literal['answered', 'clarification', 'no_result', 'error']

_CATEGORIES: dict[str, Category] = {
    'card_compare': 'player_comparison', 'attacker': 'player_recommendation',
    'attack_compare': 'team_color', 'squad_builder': 'squad', 'upgrade': 'squad', 'lineup': 'squad', 'change': 'squad', 'explain': 'squad',
    'crossing_tactics': 'tactics', 'tactics': 'tactics', 'training': 'training', 'shop': 'shop', 'patch': 'patch',
    'trait_advice': 'game_guide', 'trait_slots': 'game_guide', 'game_guide': 'game_guide',
    'ranker_insight': 'match_analysis', 'trend_insight': 'match_analysis', 'review': 'match_analysis',
}
_PRIVATE_TEXT = re.compile(
    r'https?://[^\s]+|[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\d)0(?:1[016789]|2|[3-6]\d)[ .-]?\d{3,4}[ .-]?\d{4}(?!\d)'
    r'|(?<!\d)\d{6}-[1-8]\d{6}(?!\d)|(?:비밀번호|인증번호|password|token|api[_ -]?key)\s*[:=]\s*\S+',
    re.IGNORECASE,
)


@dataclass
class Observation:
    intent: str = 'other'
    outcome: Outcome = 'answered'

    def event(self, question: str | None) -> 'FeedbackEvent':
        return FeedbackEvent(category=_CATEGORIES.get(self.intent, 'other'), outcome=self.outcome,
                             question=redact_question(question) if question else None)


class FeedbackEvent(BaseModel):
    model_config = ConfigDict(extra='forbid')

    category: Category
    outcome: Outcome
    question: str | None = Field(default=None, min_length=1, max_length=600)


def redact_question(question: str) -> str:
    return _PRIVATE_TEXT.sub('[가림]', question)[:600]


@dataclass(frozen=True)
class FeedbackDestination:
    url: str
    key: str

    def send(self, event: FeedbackEvent) -> None:
        try:
            with requests.post(self.url, headers={'Authorization': f'Bearer {self.key}'},
                               json=event.model_dump(exclude_none=True), timeout=(0.45, 0.7),
                               allow_redirects=False) as response:
                response.raise_for_status()
        except requests.RequestException:
            # The recorder is independent of the user-facing response.
            return


def feedback_destination() -> FeedbackDestination | None:
    url = os.getenv('HABIT_LAB_COACH_FEEDBACK_URL', '').strip()
    key = os.getenv('HABIT_LAB_COACH_FEEDBACK_KEY', '').strip()
    if not url or not re.fullmatch(r'[a-f0-9]{64}', key):
        return None
    try:
        address = urlsplit(url)
    except ValueError:
        return None
    private_local = (address.scheme == 'http' and address.hostname == '127.0.0.1'
                     and os.getenv('VERCEL') != '1')
    if ((address.scheme == 'https' or private_local) and address.hostname and not address.username
            and not address.password and not address.query and not address.fragment and address.path == FEEDBACK_PATH):
        return FeedbackDestination(url, key)
    return None
