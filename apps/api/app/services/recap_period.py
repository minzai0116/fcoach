"""Calendar month and display window shared by the API and local collector."""
from datetime import date, datetime, time, timedelta

from app.services.season_recap_stats import KST


def month_bounds(month: str) -> tuple[date, date]:
    first = date.fromisoformat(month + '-01')
    if first.strftime('%Y-%m') != month:
        raise ValueError('Invalid recap month')
    following = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    return first, following


def recent_bounds(checked: datetime) -> tuple[date, date]:
    today = checked.astimezone(KST).date()
    return today - timedelta(days=29), today + timedelta(days=1)


def recent_period(checked: datetime) -> dict:
    first, following = recent_bounds(checked)
    return {'kind': 'recent_30_days', 'start': first.isoformat(),
            'end': (following - timedelta(days=1)).isoformat()}


def recap_month(now: datetime | None = None, *, preview: bool = False) -> str | None:
    today = (now or datetime.now(KST)).astimezone(KST).date()
    if today.day <= 2:
        return (today.replace(day=1) - timedelta(days=1)).strftime('%Y-%m')
    if today.day >= 28 or preview:
        return today.strftime('%Y-%m')
    return None


def month_finished(month: str, checked: datetime) -> bool:
    _, following = month_bounds(month)
    # Nexon publishes match data with a two-hour delay.
    return checked.astimezone(KST) >= datetime.combine(following, time(2), KST)


def month_expiry(month: str) -> datetime:
    _, following = month_bounds(month)
    return datetime.combine(following + timedelta(days=2), time.min, KST)
