"""Demo data: a believable few months of spending for a young professional.

The data starts on the 1st of the month three months before the end date and runs through the
end date: three full months plus the current month to date.

generate_demo_transactions() is pure (no database). seed_demo_data() writes the result for one
user through TransactionService. A fixed random seed keeps the shape of the data identical for
every visitor; all dates are relative to the end date, so they move with today.
"""
import calendar
import random
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from categories import (
    BILLS_AND_UTILITIES,
    EDUCATION,
    ENTERTAINMENT,
    FOOD_AND_DINING,
    HEALTH_AND_MEDICAL,
    OTHER,
    SHOPPING,
    TRANSPORTATION,
)
from schemas import TransactionCreate, TransactionInput
from services.transaction_service import TransactionService

CHECKING = "Demo Checking"
CREDIT = "Demo Credit Card"

FULL_MONTHS = 3
DEFAULT_SEED = 2026

# Fixed monthly bills: (day of month, description, amount, category, source)
_MONTHLY = [
    (1, "Maple Street Apartments - Rent", "1300.00", BILLS_AND_UTILITIES, CHECKING),
    (2, "MTA Monthly Pass", "132.00", TRANSPORTATION, CREDIT),
    (3, "Netflix", "15.49", ENTERTAINMENT, CREDIT),
    (5, "Planet Fitness", "24.99", HEALTH_AND_MEDICAL, CREDIT),
    (9, "Spotify", "11.99", ENTERTAINMENT, CREDIT),
    (12, "Comcast Internet", "59.99", BILLS_AND_UTILITIES, CHECKING),
    (14, "Apple iCloud", "2.99", BILLS_AND_UTILITIES, CREDIT),
    (20, "Verizon Wireless", "45.00", BILLS_AND_UTILITIES, CHECKING),
]
_PAYDAYS = (1, 15)
_PAYCHECK = "2140.00"

_COFFEE = [("Starbucks", 0.55), ("Dunkin", 0.25), ("Blue Bottle Coffee", 0.20)]
_MEALS = [
    "Chipotle", "Sweetgreen", "McDonald's", "Shake Shack", "Joe's Pizza", "DoorDash",
    "Domino's", "Panera Bread",
]
_GROCERS = ["Trader Joe's", "Whole Foods", "Aldi", "Stop & Shop"]
# Shopping per full month (events, target total in dollars): grows month over month.
# The current, partial month keeps the pace of the last full month, prorated.
_SHOP_EVENTS = [6, 9, 12]
_SHOP_TOTALS = [150.0, 340.0, 520.0]
_SHOP_PARTIAL_EVENTS = 13
_SHOP_PARTIAL_TOTAL = 600.0
_LAPTOP = ("Apple Store", "1299.00")
_SHOPS = [
    ("Amazon", 0.50), ("Target", 0.15), ("Uniqlo", 0.10), ("Nike", 0.08),
    ("Sephora", 0.10), ("Etsy", 0.07),
]


def _money(value: float) -> Decimal:
    return Decimal(str(round(value, 2)))


def _pick(rng: random.Random, weighted: list[tuple[str, float]]) -> str:
    return rng.choices([n for n, _ in weighted], weights=[w for _, w in weighted])[0]


def _first_of_month(end: date, months_back: int) -> date:
    index = end.year * 12 + (end.month - 1) - months_back
    return date(index // 12, index % 12 + 1, 1)


def generate_demo_transactions(
    end_date: date | None = None, seed: int = DEFAULT_SEED
) -> list[TransactionInput]:
    """Transactions from the 1st of the month three months before end_date through end_date
    (default today), oldest first.

    Story baked in for the chat to find: shopping grows over the three full months, one large
    laptop purchase in the most recent full month, and Amazon shows up again and again.
    """
    end = end_date or date.today()
    start = _first_of_month(end, FULL_MONTHS)
    n_days = (end - start).days + 1
    rng = random.Random(seed)
    out: list[TransactionInput] = []

    def add(d: date, amount, kind: str, category: str, description: str, source: str) -> None:
        out.append(
            TransactionInput(
                amount=amount if isinstance(amount, Decimal) else _money(amount),
                transaction_type=kind,
                category=category,
                description=description,
                date=d,
                source=source,
            )
        )

    def card(prob_credit: float = 0.7) -> str:
        return CREDIT if rng.random() < prob_credit else CHECKING

    for i in range(n_days):
        d = start + timedelta(days=i)
        weekday = d.weekday()  # Monday = 0

        # Income and fixed bills, anchored to the calendar day of the month
        if d.day in _PAYDAYS:
            add(d, Decimal(_PAYCHECK), "credit", OTHER, "Direct Deposit - Northwind Labs", CHECKING)
        for day, desc, amount, category, source in _MONTHLY:
            if d.day == day:
                add(d, Decimal(amount), "debit", category, desc, source)
        if d.day == 8:
            add(d, rng.uniform(46, 82), "debit", BILLS_AND_UTILITIES, "City Power & Light", CHECKING)

        # Groceries: a big shop every Saturday, sometimes a midweek top-up
        if weekday == 5:
            add(d, rng.uniform(48, 115), "debit", FOOD_AND_DINING, rng.choice(_GROCERS), CHECKING)
        elif weekday == 2 and rng.random() < 0.35:
            add(d, rng.uniform(14, 42), "debit", FOOD_AND_DINING, rng.choice(_GROCERS), CHECKING)

        # Coffee on most weekdays
        if weekday < 5 and rng.random() < 0.55:
            add(d, rng.uniform(3.9, 7.8), "debit", FOOD_AND_DINING, _pick(rng, _COFFEE), card(0.75))

        # Meals out: lunch or dinner most days, more on weekends
        if rng.random() < (0.6 if weekday >= 4 else 0.35):
            add(d, rng.uniform(9, 46), "debit", FOOD_AND_DINING, rng.choice(_MEALS), card(0.7))

        # Rides a couple of times a week
        if rng.random() < 0.2:
            lyft = rng.random() < 0.25
            add(d, rng.uniform(9, 33), "debit", TRANSPORTATION, "Lyft" if lyft else "Uber", card(0.8))

        # Occasional extras
        if rng.random() < 0.045:
            add(d, rng.uniform(7, 29), "debit", HEALTH_AND_MEDICAL, "CVS Pharmacy", card(0.6))
        if rng.random() < 0.05:
            add(d, rng.uniform(13, 31), "debit", ENTERTAINMENT, "AMC Theatres", CREDIT)
        if rng.random() < 0.02:
            add(d, rng.uniform(9, 32), "debit", ENTERTAINMENT, "Steam", CREDIT)
        if rng.random() < 0.035:
            add(d, rng.uniform(15, 60), "credit", OTHER, "Venmo - Split Dinner", CHECKING)
        if rng.random() < 0.025:
            add(d, rng.choice([20, 40, 60]), "debit", OTHER, "ATM Withdrawal", CHECKING)

    # Shopping, planned per month so it rises across the three full months for any end date
    for k in range(FULL_MONTHS + 1):
        month_start = _first_of_month(end, FULL_MONTHS - k)
        last_day = end.day if k == FULL_MONTHS else calendar.monthrange(month_start.year, month_start.month)[1]
        if k < FULL_MONTHS:
            count, total = _SHOP_EVENTS[k], _SHOP_TOTALS[k] * rng.uniform(0.96, 1.04)
        else:
            share = end.day / calendar.monthrange(end.year, end.month)[1]
            count, total = round(_SHOP_PARTIAL_EVENTS * share), _SHOP_PARTIAL_TOTAL * share
        days = sorted(rng.sample(range(1, last_day + 1), min(count, last_day)))
        weights = [rng.uniform(0.5, 1.5) for _ in days]
        for day, w in zip(days, weights):
            add(month_start.replace(day=day), total * w / sum(weights), "debit", SHOPPING,
                _pick(rng, _SHOPS), CREDIT)
        if k == FULL_MONTHS - 1:  # the one large purchase: most recent full month
            add(month_start.replace(day=rng.randint(8, 22)), Decimal(_LAPTOP[1]), "debit",
                SHOPPING, _LAPTOP[0], CREDIT)

    # Education: textbooks early on, an online course, and a second textbook trip
    add(start + timedelta(days=4 + rng.randint(0, 3)), rng.uniform(70, 130), "debit", EDUCATION, "Campus Bookstore", CREDIT)
    add(start + timedelta(days=int(n_days * 0.33) + rng.randint(0, 5)), Decimal("49.00"), "debit", EDUCATION, "Coursera", CREDIT)
    add(start + timedelta(days=int(n_days * 0.7) + rng.randint(0, 3)), rng.uniform(40, 95), "debit", EDUCATION, "Campus Bookstore", CREDIT)

    out.sort(key=lambda t: t.date)
    return out


async def seed_demo_data(
    session: AsyncSession, user_id: str, end_date: date | None = None
) -> int:
    """Write the demo transactions for user_id in one batch. Returns the number of rows."""
    rows = [
        TransactionCreate(**t.model_dump(), user_id=user_id)
        for t in generate_demo_transactions(end_date)
    ]
    return await TransactionService().bulk_create(session, rows)
