from datetime import date, timedelta

OFFER_MEMORY_DAYS = 30


def offer_memory_cutoff(today: date) -> date:
    return today - timedelta(days=OFFER_MEMORY_DAYS)
