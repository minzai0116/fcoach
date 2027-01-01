"""Build a position and budget profile from complete ranked starting elevens."""

from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median


ATTACK = frozenset('ST CF LS RS LW RW LM RM LAM CAM RAM LF RF'.split())
CENTER_BACK = frozenset('CB LCB RCB SW'.split())
_MIDFIELD = frozenset('CM LCM RCM CDM LDM RDM'.split())
_FULL_BACK = frozenset('LB RB LWB RWB'.split())
_GROUPS = (ATTACK, CENTER_BACK, _MIDFIELD, _FULL_BACK, {'GK'})
POSITION_GROUP = {slot: group for group, slots in enumerate(_GROUPS) for slot in slots}
_PER_POSITION_WEIGHTS = (18, 12, 5, 2.5, .6)
_MIN_ALLOCATION_SAMPLES = 4
_POSITION_FAMILY = {
    slot: role for role, slots in enumerate((
        'ST LS RS CF', 'LM LW LAM LF', 'RM RW RAM RF', 'CAM', 'CB LCB RCB SW',
        'CDM LDM RDM', 'CM LCM RCM', 'LB LWB', 'RB RWB', 'GK',
    )) for slot in slots.split()
}


def current_lineups(item: object, today: date) -> dict:
    if not isinstance(item, dict):
        return {}
    try:
        day = date.fromisoformat(item.get('date', ''))
    except (TypeError, ValueError):
        return {}
    rows = item.get('rows')
    if not today - timedelta(days=7) <= day <= today or not isinstance(rows, list) or len(rows) > 80:
        return {}
    clean = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        color, formation, listed, cards = (row.get(field) for field in ('color', 'formation', 'listed_bp', 'cards'))
        if (not isinstance(color, str) or len(color) > 50 or not isinstance(formation, str) or len(formation) > 12
                or type(listed) is not int or not 0 < listed < 10**17 or not isinstance(cards, list) or len(cards) != 11):
            continue
        if not all(isinstance(card, list) and len(card) == 4 and isinstance(card[0], str)
                   and card[0] in POSITION_GROUP and type(card[1]) is int and 10**8 <= card[1] < 10**9
                   and type(card[2]) is int and 1 <= card[2] <= 13 and type(card[3]) is int and 0 <= card[3] < 10**17
                   for card in cards):
            continue
        if len({card[0] for card in cards}) != 11 or len({card[1] % 1_000_000 for card in cards}) != 11:
            continue
        clean.append({'color': color, 'formation': formation, 'listed_bp': listed, 'cards': cards})
    return {'date': day.isoformat(), 'rows': clean} if clean else {}


@dataclass(frozen=True, slots=True)
class RankerProfile:
    matches: int
    comparable: int
    exact: Counter
    players: Counter
    bounds: tuple[tuple[int, int], ...]
    budget: int
    allocation_basis: str

    def usage(self, slot: str, sp_id: int, grade: int) -> tuple[int, int]:
        role = _POSITION_FAMILY[slot]
        return self.exact[role, sp_id, grade], self.players[role, sp_id % 1_000_000]

    def allocation_cost(self, group: int, bp: int) -> float:
        low, high = self.bounds[group]
        underweight = 1.7 if group == 1 else 1.1
        return (underweight * max(0, low - bp) + 2 * max(0, bp - high)) * 100 / self.budget


def _shares(weights: list[float]) -> list[float]:
    total = sum(weights)
    return [weight / total for weight in weights]


def summarize_lineups(snapshot: dict, formation: str, slots: tuple[str, ...], team: str, budget: int) -> RankerProfile:
    expected = Counter(POSITION_GROUP[slot] for slot in slots)
    defaults = _shares([expected[group] * weight for group, weight in enumerate(_PER_POSITION_WEIGHTS)])
    formation_matches, same_matches, team_matches = [], [], []
    formation_shares, same_shares, positional_shares = [], [], []
    for row in snapshot.get('rows', ()):
        cards = row['cards']
        groups = [POSITION_GROUP[card[0]] for card in cards]
        counts = Counter(groups)
        same_formation = row['formation'] == formation and counts == expected
        is_team = bool(team) and row['color'] == team
        if 5 * budget <= 10 * row['listed_bp'] <= 20 * budget:
            if is_team:
                team_matches.append(cards)
            if same_formation:
                formation_matches.append(cards)
                if is_team:
                    same_matches.append(cards)
        if not all(card[3] for card in cards):
            continue
        total = sum(card[3] for card in cards)
        if not 6 * budget <= 10 * total <= 15 * budget:
            continue
        spent = [0] * len(_GROUPS)
        for group, card in zip(groups, cards):
            spent[group] += card[3] / total
        if same_formation:
            formation_shares.append(spent)
            if is_team:
                same_shares.append(spent)
        # Transfer per-starter spending to the requested formation, then renormalize.
        positional_shares.append(_shares([
            share * expected[group] / counts[group] if counts[group] else defaults[group]
            for group, share in enumerate(spent)
        ]))
    relevant = next((matches for matches in (same_matches, team_matches) if len(matches) >= 3), formation_matches)
    exact = Counter((_POSITION_FAMILY[slot], sp_id, grade) for cards in relevant for slot, sp_id, grade, _ in cards)
    players = Counter((_POSITION_FAMILY[slot], sp_id % 1_000_000) for cards in relevant for slot, sp_id, _, _ in cards)
    basis, allocations = next(
        ((basis, shares) for basis, shares in (
            ('team_formation', same_shares), ('formation', formation_shares), ('positions', positional_shares),
        ) if len(shares) >= _MIN_ALLOCATION_SAMPLES),
        ('default', []),
    )
    bounds = []
    for group, shares in enumerate(zip(*(allocations or [defaults]))):
        mid = median(shares)
        minimum_slack = (.07, .04, .035, .025, .005)[group] if basis == 'default' else (.05 if group < 4 else .005)
        slack = max(median(abs(share - mid) for share in shares), minimum_slack)
        bounds.append((int(max(0, mid - slack) * budget * .9), int((mid + slack) * budget)))
    return RankerProfile(len(relevant), len(allocations), exact, players, tuple(bounds), budget, basis)
