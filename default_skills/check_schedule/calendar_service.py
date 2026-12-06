import threading
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from speech import schedule_answer


SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
# Seconds the Google sign-in page may take before the request gives up.
SIGN_IN_TIMEOUT_SECONDS = 120
LOCAL_TIMEZONE = "Asia/Bangkok"
# The answer is spoken without the model reading it, so every event is read.
PAGE_SIZE = 250
MAX_DESCRIPTION_CHARS = 300


class CalendarService:

    def __init__(self, project_root, token_path):

        self.credentials_path = (
            Path(project_root) / "secrets" / "google_credentials.json"
        )
        self.token_path = Path(token_path) if token_path else None
        self.service = None
        self.service_lock = threading.Lock()

    def get_service(self, force_reauthorize=False):

        with self.service_lock:

            if self.service is not None and not force_reauthorize:
                return self.service

            if self.token_path is None:
                raise RuntimeError("No signed-in user data directory is set")

            credentials = None

            if self.token_path.exists() and not force_reauthorize:
                credentials = Credentials.from_authorized_user_file(
                    str(self.token_path),
                    SCOPES,
                )

            if not credentials or not credentials.valid:

                if (
                    credentials
                    and credentials.expired
                    and credentials.refresh_token
                ):
                    try:
                        credentials.refresh(Request())
                    except RefreshError:
                        credentials = None

                if not credentials or not credentials.valid:

                    if not self.credentials_path.exists():
                        raise FileNotFoundError(
                            "google_credentials.json was not found"
                        )

                    flow = InstalledAppFlow.from_client_secrets_file(
                        str(self.credentials_path),
                        SCOPES,
                    )
                    # A closed sign-in tab sends nothing back; without a limit
                    # this would wait forever and hold up the whole system.
                    credentials = flow.run_local_server(
                        port=0, timeout_seconds=SIGN_IN_TIMEOUT_SECONDS
                    )

                self.token_path.parent.mkdir(parents=True, exist_ok=True)
                self.token_path.write_text(
                    credentials.to_json(),
                    encoding="utf-8",
                )

            self.service = build(
                "calendar",
                "v3",
                credentials=credentials,
                cache_discovery=False,
            )

            return self.service

    def normalize_event(self, event):

        start_data = event.get("start", {})
        end_data = event.get("end", {})

        return {
            "summary": event.get("summary", ""),
            "start": start_data.get("date") or start_data.get("dateTime", ""),
            "end": end_data.get("date") or end_data.get("dateTime", ""),
            "all_day": "date" in start_data,
            "location": event.get("location", ""),
            "description": event.get("description", "")[:MAX_DESCRIPTION_CHARS],
        }

    @staticmethod
    def build_read_range(period):
        """Local start and exclusive end of the period."""
        today = datetime.now(ZoneInfo(LOCAL_TIMEZONE)).date()

        if period == "today":
            start = today
            days = 1
        elif period == "tomorrow":
            start = today + timedelta(days=1)
            days = 1
        elif period in {"this_week", "next_week"}:
            # Weeks run Monday to Sunday.
            start = today - timedelta(days=today.weekday())
            if period == "next_week":
                start += timedelta(days=7)
            days = 7
        else:
            raise ValueError("period must be today, tomorrow, this_week, or next_week")

        return (
            datetime.combine(start, time.min, tzinfo=ZoneInfo(LOCAL_TIMEZONE)),
            datetime.combine(
                start + timedelta(days=days), time.min, tzinfo=ZoneInfo(LOCAL_TIMEZONE)
            ),
        )

    @staticmethod
    def _parse_time(value):
        """A date for an all-day event, else a local datetime."""
        if "T" not in value:
            return date.fromisoformat(value)
        return datetime.fromisoformat(value).astimezone(ZoneInfo(LOCAL_TIMEZONE))

    def read_events(self, period):

        start, end = self.build_read_range(period)
        if period == "this_week":
            # Only what has not ended yet; Google keeps an event that is
            # still going on.
            start = datetime.now(ZoneInfo(LOCAL_TIMEZONE))
        items, page_token = [], None
        while True:
            result = (
                self.get_service()
                .events()
                .list(
                    calendarId="primary",
                    singleEvents=True,
                    showDeleted=False,
                    orderBy="startTime",
                    timeMin=start.isoformat(),
                    timeMax=end.isoformat(),
                    maxResults=PAGE_SIZE,
                    pageToken=page_token,
                )
                .execute()
            )
            items += result.get("items", [])
            page_token = result.get("nextPageToken")
            if not page_token:
                break

        events = [self.normalize_event(event) for event in items]
        spoken = [
            {**event, "start": self._parse_time(event["start"]), "end": self._parse_time(event["end"])}
            for event in events
        ]
        return {
            "period": period,
            "events": events,
            "response": schedule_answer(period, spoken, start.date()),
        }
