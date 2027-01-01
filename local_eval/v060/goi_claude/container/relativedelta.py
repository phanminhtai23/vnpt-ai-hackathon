"""Small stand-in for dateutil.relativedelta, which scripts often import and the container lacks."""

import calendar
from datetime import date, datetime, timedelta


class relativedelta:
    def __init__(self, dt1=None, dt2=None, years=0, months=0, weeks=0, days=0, hours=0, minutes=0, seconds=0,
                 year=None, month=None, day=None):
        total = years * 12 + months
        self.days, self.hours, self.minutes, self.seconds = days + 7 * weeks, hours, minutes, seconds
        self.year, self.month, self.day = year, month, day
        if dt1 is not None and dt2 is not None:
            total = (dt1.year - dt2.year) * 12 + dt1.month - dt2.month
            step = -1 if dt1 >= dt2 else 1
            while (dt1 - (dt2 + relativedelta(months=total))).total_seconds() * step > 0:
                total += step
            rest = dt1 - (dt2 + relativedelta(months=total))
            seconds = int(rest.total_seconds())
            sign = -1 if seconds < 0 else 1
            self.days = sign * (abs(seconds) // 86400)
            rest = abs(seconds) % 86400
            self.hours, self.minutes, self.seconds = sign * (rest // 3600), sign * (rest % 3600 // 60), sign * (rest % 60)
        sign = -1 if total < 0 else 1
        self.years, self.months = sign * (abs(total) // 12), sign * (abs(total) % 12)

    def __radd__(self, other):
        if not isinstance(other, (date, datetime)):
            return NotImplemented
        count = (self.year or other.year) * 12 + (self.month or other.month) - 1 + self.years * 12 + self.months
        year, month = divmod(count, 12)
        day = min(self.day or other.day, calendar.monthrange(year, month + 1)[1])
        return other.replace(year=year, month=month + 1, day=day) + timedelta(days=self.days, hours=self.hours, minutes=self.minutes, seconds=self.seconds)

    __add__ = __radd__

    def __neg__(self):
        return relativedelta(months=-(self.years * 12 + self.months), days=-self.days, hours=-self.hours, minutes=-self.minutes, seconds=-self.seconds)

    def __rsub__(self, other):
        return other + (-self)

    def __repr__(self):
        return f"relativedelta(years={self.years}, months={self.months}, days={self.days})"
