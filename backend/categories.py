"""Single source of truth for transaction category names."""

FOOD_AND_DINING = "Food & Dining"
TRANSPORTATION = "Transportation"
ENTERTAINMENT = "Entertainment"
SHOPPING = "Shopping"
HEALTH_AND_MEDICAL = "Health & Medical"
EDUCATION = "Education"
BILLS_AND_UTILITIES = "Bills & Utilities"
OTHER = "Other"  # fallback when nothing matches

CATEGORIES: list[str] = [
    FOOD_AND_DINING,
    TRANSPORTATION,
    ENTERTAINMENT,
    SHOPPING,
    HEALTH_AND_MEDICAL,
    EDUCATION,
    BILLS_AND_UTILITIES,
    OTHER,
]
