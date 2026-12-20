from decimal import Decimal


def budget_clause(amount: int) -> str:
    return f'{Decimal(amount) / 100_000_000:f}억 이하'


def format_bp(amount: int) -> str:
    parts = []
    for size, unit in ((10**16, '경'), (10**12, '조'), (10**8, '억'), (10**4, '만')):
        count, amount = divmod(amount, size)
        if count:
            digits = f'{count // 1000}천' if unit == '만' and count % 1000 == 0 else f'{count:,}'
            parts.append(digits + unit)
    if amount or not parts:
        parts.append(f'{amount:,}')
    return ' '.join(parts) + ' BP'
