"""The spoken Thai answer for a weather forecast."""
from datetime import date


DAY_NAMES = ["จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์", "อาทิตย์"]
PERIOD_NAMES = {
    "now": "ตอนนี้",
    "today": "วันนี้",
    "tomorrow": "พรุ่งนี้",
    "this_week": "สัปดาห์นี้",
}
# WMO weather codes from Open-Meteo, as (highest code, spoken words).
CONDITIONS = [
    (0, "ท้องฟ้าแจ่มใส"),
    (2, "มีเมฆบางส่วน"),
    (3, "มีเมฆมาก"),
    (48, "มีหมอก"),
    (57, "มีฝนปรอย"),
    (61, "มีฝนเล็กน้อย"),
    (64, "มีฝนปานกลาง"),
    (79, "มีฝนตกหนัก"),  # 65-67, and snow codes that do not happen in Thailand
    (80, "มีฝนเล็กน้อย"),
    (81, "มีฝนปานกลาง"),
    (94, "มีฝนตกหนัก"),
    (99, "มีฝนฟ้าคะนอง"),
]
# Clear, cloudy, fog and drizzle count as good weather; from rain up it is bad.
FIRST_BAD_CODE = 61


def condition(code: int) -> str:
    for highest, words in CONDITIONS:
        if code <= highest:
            return words
    return CONDITIONS[-1][1]


def _rain(probability: int | None) -> str:
    return "" if probability is None else f" โอกาสฝนตก {probability} เปอร์เซ็นต์"


def _day_text(day: dict) -> str:
    """Condition, temperatures and rain chance of one day."""
    return (
        f"{condition(day['code'])} อุณหภูมิ {day['min']} ถึง {day['max']} องศา"
        + _rain(day["rain"])
    )


def _join_days(names: list[str]) -> str:
    """วันศุกร์กับวันอาทิตย์, วันพฤหัสบดีกับวันศุกร์และวันอาทิตย์"""
    if len(names) <= 2:
        return "กับ".join(names)
    return "กับ".join(names[:-1]) + "และ" + names[-1]


def _join(texts: list[str]) -> str:
    """A กับB และ C, the same joining as the calendar answer."""
    if len(texts) == 1:
        return texts[0]
    return " กับ".join(texts[:-1]) + " และ " + texts[-1]


def weather_answer(period: str, place: str, current: dict | None, days: list[dict]) -> str:
    """current holds code, temp and rain for now; days hold date, code, min,
    max and rain, first day first, ending on the last day of the period."""
    name = PERIOD_NAMES[period]
    if period == "now":
        return (
            f"{name}ที่{place}{condition(current['code'])} "
            f"อุณหภูมิ {current['temp']} องศา{_rain(current['rain'])}ครับ"
        )
    if period != "this_week" or len(days) == 1:
        return f"{name}ที่{place}{_day_text(days[0])}ครับ"

    def day_name(day: date) -> str:
        return f"วัน{DAY_NAMES[day.weekday()]}"

    good = [day for day in days if day["code"] < FIRST_BAD_CODE]
    bad = [day for day in days if day["code"] >= FIRST_BAD_CODE]
    if not bad:
        return f"{name}ที่{place}อากาศดีทุกวันครับ"

    # Bad days with the same condition are spoken together, in order.
    groups: dict[str, list[str]] = {}
    for day in bad:
        groups.setdefault(condition(day["code"]), []).append(day_name(day["date"]))
    bad_text = _join([_join_days(names) + words for words, names in groups.items()])
    if len(bad) == 1:
        bad_text += _rain(bad[0]["rain"])

    if not good:
        return f"{name}ที่{place} {bad_text}ครับ"
    good_text = _join_days([day_name(day["date"]) for day in good])
    return f"{name}ที่{place} {good_text}อากาศค่อนข้างดี แต่{bad_text}ครับ"
