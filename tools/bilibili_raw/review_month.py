"""Select the calendar month for the Bilibili note and release workers."""
from calendar import monthrange
from datetime import datetime, timedelta, timezone
from pathlib import Path
import os

MONTH = os.environ.get("FINML_BILI_REVIEW_MONTH", "202611")
START = datetime.strptime(MONTH, "%Y%m").replace(tzinfo=timezone(timedelta(hours=8)))
if START.strftime("%Y%m") != MONTH:
    raise ValueError("Expected FINML_BILI_REVIEW_MONTH in YYYYMM format")
LAST = START.replace(day=monthrange(START.year, START.month)[1])
if through := os.environ.get("FINML_BILI_REVIEW_THROUGH"):
    last_day = datetime.strptime(through, "%Y-%m-%d").replace(tzinfo=START.tzinfo)
    if not START <= last_day <= LAST:
        raise ValueError("FINML_BILI_REVIEW_THROUGH must be in the selected month")
    LAST = last_day
END = LAST + timedelta(days=1)
RANGE = START.strftime("%Y%m%d") + "_" + LAST.strftime("%Y%m%d")
ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "data/info_scope_audit" / ("bilibili_" + MONTH)
