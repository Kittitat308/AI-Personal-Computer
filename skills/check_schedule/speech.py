"""The spoken Thai answer for a list of calendar events."""
from datetime import date, datetime


DAY_NAMES = ["จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์", "อาทิตย์"]
PERIOD_NAMES = {
    "today": "วันนี้",
    "tomorrow": "พรุ่งนี้",
    "this_week": "สัปดาห์นี้",
    "next_week": "สัปดาห์หน้า",
}


def spoken_time(hour: int, minute: int) -> str:
    """Thai spoken time, such as 9 โมงครึ่ง, บ่าย 2 โมง, or 2 ทุ่ม 15 นาที."""
    # The hour with and without its เช้า/เย็น ending; the ending is dropped
    # when minutes follow, as in 9 โมงครึ่ง.
    if hour == 0:
        full = short = "เที่ยงคืน"
    elif hour <= 5:
        full = short = f"ตี {hour}"
    elif hour <= 11:
        full, short = f"{hour} โมงเช้า", f"{hour} โมง"
    elif hour == 12:
        full = short = "เที่ยง"
    elif hour == 13:
        full = short = "บ่ายโมง"
    elif hour <= 15:
        full = short = f"บ่าย {hour - 12} โมง"
    elif hour <= 18:
        full, short = f"{hour - 12} โมงเย็น", f"{hour - 12} โมง"
    else:
        full = short = f"{hour - 18} ทุ่ม"
    if minute == 0:
        return full
    if minute == 30:
        # "ตี 1 ครึ่ง" needs a space after the number; "9 โมงครึ่ง" does not.
        return f"{short}{' ' if short[-1].isdigit() else ''}ครึ่ง"
    return f"{short} {minute} นาที"


def spoken_date(day: date) -> str:
    return f"วัน{DAY_NAMES[day.weekday()]}ที่ {day.day}"


def _event_text(event: dict, start: datetime | date, end: datetime | date) -> str:
    parts = [event.get("summary") or "นัดหมายไม่มีชื่อ"]
    if not event.get("all_day"):
        time_text = f"เวลา {spoken_time(start.hour, start.minute)} ถึง "
        if end.date() != start.date():
            time_text += f"{spoken_date(end.date())} "
        parts.append(time_text + spoken_time(end.hour, end.minute))
    if event.get("location"):
        parts.append(f"ที่{event['location']}")
    return " ".join(parts)


def schedule_answer(period: str, events: list[dict], first_day: date) -> str:
    """events hold the parsed "start" and "end" (date or datetime) next to the
    calendar fields. first_day is the earliest day an event is listed under,
    so an event that began before it is spoken with that day."""
    name = PERIOD_NAMES[period]
    remaining = "ที่เหลือ" if period == "this_week" else ""
    if not events:
        return f"{name}ไม่มีนัดหมาย{remaining}{'แล้ว' if remaining else ''}ครับ"

    if period in {"today", "tomorrow"}:
        texts = [_event_text(event, event["start"], event["end"]) for event in events]
        return f"{name}คุณมีนัดหมาย {len(events)} รายการ คือ {_join(texts)}"

    # Events grouped by the day they are spoken with, in order.
    days: dict[date, list[str]] = {}
    for event in events:
        start = event["start"]
        day = max(start if isinstance(start, date) and not isinstance(start, datetime) else start.date(), first_day)
        days.setdefault(day, []).append(_event_text(event, start, event["end"]))
    lines = [f"{name}คุณมีนัดหมาย{remaining} {len(events)} รายการ"]
    lines += [f"{spoken_date(day)} มี {_join(texts)}" for day, texts in days.items()]
    return " ".join(lines)


def _join(texts: list[str]) -> str:
    """A กับ B และ C: items are joined with กับ, the last one with และ."""
    if len(texts) == 1:
        return texts[0]
    return " กับ".join(texts[:-1]) + " และ " + texts[-1]
