"""Pure maths for deposits (no Django imports, so it can be tested anywhere).

FD  : compounded quarterly           A = P * (1 + r/400) ** (4 * t)        t in years
RD  : each monthly instalment is compounded quarterly for the months it stays invested
"""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

PREMATURE_PENALTY = 1.0          # % pointed deducted from the rate on early closure
MIN_MONTHS_FOR_INTEREST = 3      # closing before this earns no interest
SENIOR_AGE = 60


def money(x):
    return Decimal(str(round(float(x), 2))).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def fd_maturity(principal, annual_rate, months):
    p, r = float(principal), float(annual_rate)
    if months <= 0:
        return money(p)
    return money(p * (1 + r / 400) ** (4 * months / 12))


def rd_maturity(monthly, annual_rate, months):
    m, r = float(monthly), float(annual_rate)
    total = 0.0
    for i in range(1, int(months) + 1):
        remaining = months - i + 1          # instalment i is deposited at the start of month i
        total += m * (1 + r / 400) ** (4 * remaining / 12)
    return money(total)


def months_between(start, end):
    """Whole months elapsed between two dates (never negative)."""
    if not start or end < start:
        return 0
    months = (end.year - start.year) * 12 + end.month - start.month
    if end.day < start.day:
        months -= 1
    return max(months, 0)


def age_on(dob, today=None):
    if not dob:
        return None
    today = today or date.today()
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def is_senior(dob, today=None):
    age = age_on(dob, today)
    return age is not None and age >= SENIOR_AGE


def maturity(kind, amount, rate, months):
    return rd_maturity(amount, rate, months) if kind == 'RD' else fd_maturity(amount, rate, months)


def invested(kind, amount, months):
    amount = Decimal(str(amount))
    return money(amount * months) if kind == 'RD' else money(amount)


def close_payout(kind, amount, rate, tenure, paid, elapsed, matured):
    """Amount credited when a deposit is closed.
    matured -> full scheme rate; premature -> (rate - 1%) for the period actually run, nothing under 3 months."""
    rate = float(rate)
    if kind == 'FD':
        if matured:
            return fd_maturity(amount, rate, tenure)
        if elapsed < MIN_MONTHS_FOR_INTEREST:
            return money(amount)
        return fd_maturity(amount, max(rate - PREMATURE_PENALTY, 0), elapsed)
    # RD
    paid = int(paid)
    if matured:
        return rd_maturity(amount, rate, tenure if paid >= tenure else paid)
    if paid < MIN_MONTHS_FOR_INTEREST:
        return money(float(amount) * paid)
    return rd_maturity(amount, max(rate - PREMATURE_PENALTY, 0), paid)
