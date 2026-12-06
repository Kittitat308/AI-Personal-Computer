import json
from datetime import date, datetime, timedelta
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from speech import weather_answer


LOCAL_TIMEZONE = "Asia/Bangkok"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
# Free without a key; it only answers over plain http.
IP_LOCATION_URL = "http://ip-api.com/json/"
TIMEOUT_SECONDS = 10
OFFLINE_RESPONSE = "ตรวจสอบสภาพอากาศไม่ได้ เนื่องจากอินเทอร์เน็ตมีปัญหาครับ"


def _get_json(url: str, params: dict) -> dict:
    with urlopen(f"{url}?{urlencode(params)}", timeout=TIMEOUT_SECONDS) as response:
        return json.load(response)


def find_place(name: str) -> dict | None:
    """The first match for a Thai or English place name in Thailand."""
    result = _get_json(GEOCODING_URL, {
        "name": name,
        "count": 1,
        "language": "th",
        "countryCode": "TH",
    })
    matches = result.get("results") or []
    return matches[0] if matches else None


def ip_city() -> str:
    """The city of this machine's internet address, such as Chiang Mai.
    It is the provider's location, so it can be a city some way off."""
    result = _get_json(IP_LOCATION_URL, {"fields": "status,city"})
    return result.get("city", "") if result.get("status") == "success" else ""


def _round(value) -> int | None:
    return None if value is None else round(value)


def read_weather(place: str, period: str) -> dict:
    try:
        return _read_weather(place, period)
    except (URLError, TimeoutError):
        return {"period": period, "response": OFFLINE_RESPONSE, "failed": True}


def _read_weather(place: str, period: str) -> dict:
    place = place.strip() or ip_city()
    if not place:
        return {"period": period, "response": "ต้องการดูอากาศที่ไหนครับ", "failed": True}
    found = find_place(place)
    if found is None:
        return {"period": period, "response": f"ไม่พบสถานที่ชื่อ {place} ครับ", "failed": True}

    today = datetime.now(ZoneInfo(LOCAL_TIMEZONE)).date()
    if period in {"now", "today"}:
        last = today
    elif period == "tomorrow":
        last = today + timedelta(days=1)
    elif period == "this_week":
        last = today + timedelta(days=6 - today.weekday())
    else:
        raise ValueError("period must be now, today, tomorrow, or this_week")

    forecast = _get_json(FORECAST_URL, {
        "latitude": found["latitude"],
        "longitude": found["longitude"],
        "timezone": LOCAL_TIMEZONE,
        "forecast_days": (last - today).days + 1,
        "current": "temperature_2m,weather_code",
        "hourly": "precipitation_probability",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                 "precipitation_probability_max",
    })

    daily = forecast["daily"]
    days = [
        {
            "date": date.fromisoformat(day),
            "code": daily["weather_code"][i],
            "min": _round(daily["temperature_2m_min"][i]),
            "max": _round(daily["temperature_2m_max"][i]),
            "rain": _round(daily["precipitation_probability_max"][i]),
        }
        for i, day in enumerate(daily["time"])
    ]
    if period == "tomorrow":
        days = days[1:]

    current = None
    if period == "now":
        now = forecast["current"]
        hourly = forecast["hourly"]
        # The rain chance of the hour that holds the current time.
        hour = now["time"][:13] + ":00"
        rain = hourly["precipitation_probability"][hourly["time"].index(hour)]
        current = {
            "code": now["weather_code"],
            "temp": _round(now["temperature_2m"]),
            "rain": _round(rain),
        }

    return {
        "period": period,
        "place": found["name"],
        "response": weather_answer(period, found["name"], current, days),
    }
