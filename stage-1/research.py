"""Pluggable research function.

Interface: research(domain, clock_time) -> {"fields": {...}, "spent_units": int,
"any_call_succeeded": bool}.  W1 stub: no provider calls, every field unknown.
"""
import asyncio
import os

FIELD_NAMES = ["legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total"]


def unknown_field():
    return {"value": None, "status": "unknown", "citations": []}


async def research(domain, clock_time):
    delay = float(os.environ.get("DOSSIER_STUB_DELAY", "0") or 0)
    if delay > 0:
        await asyncio.sleep(delay)
    return {
        "fields": {n: unknown_field() for n in FIELD_NAMES},
        "spent_units": 0,
        "any_call_succeeded": True,
    }
