"""Dates and numbers as Vietnamese documents write them. Available to every script as `tien_ich`, also through `web`."""

import calendar
import re
from datetime import date, datetime, timedelta


def ngay(value):
    """date from '2026-07-13', '13/07/2026', '13.07.2026', '13-07-2026 08:30', 'ngày 13 tháng 7 năm 2026', datetime, or None if empty."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date) or value is None:
        return value
    if isinstance(value, (int, float)):
        return date(1899, 12, 30) + timedelta(days=int(value))
    text = str(value).strip()
    if text in ("", "-", "–", "—", "None"):
        return None
    found = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if found:
        return date(*map(int, found.groups()))
    found = re.search(r"(\d{1,2})\s*(?:[-/.]|tháng)\s*(\d{1,2})\s*(?:[-/.]|năm)\s*(\d{4})", text, re.I)
    if found:
        day, month, year = map(int, found.groups())
        return date(year, month, day)
    raise ValueError(f"không đọc được ngày từ {value!r}")


def so(value):
    """Number from '15.000.000 đ', '1.234,5', '1,234.5', '12,5%', '(500)', '-3'. None if empty. A percent stays 12.5."""
    if value is None or isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    found = re.search(r"\d[\d.,\s\u00a0]*", text)
    if not found:
        return None
    digits = re.sub(r"[\s\u00a0]", "", found[0]).rstrip(".,")
    marks = re.findall(r"[.,]", digits)
    if len(set(marks)) == 2:
        thousands = marks[0]
        digits = digits.replace(thousands, "").replace(",", ".")
    elif marks and re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", digits):
        digits = re.sub(r"[.,]", "", digits)
    else:
        digits = digits.replace(",", ".")
    number = float(digits)
    if re.search(r"[-−–(]\s*$", text[:found.start()]):
        number = -number
    return int(number) if number == int(number) else number


def cong_thang(value, months):
    """Same day `months` later, the last day of the month where that day does not exist."""
    start = ngay(value)
    index = start.year * 12 + start.month - 1 + months
    year, month = index // 12, index % 12 + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))
