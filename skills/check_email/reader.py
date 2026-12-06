import base64
import html
import re
import threading
from datetime import datetime, timedelta
from email import policy
from email.parser import BytesParser
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build


SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
# Seconds the Google sign-in page may take before the request gives up.
SIGN_IN_TIMEOUT_SECONDS = 120
# A local model with a 4096-token context can read about this much.
MAX_RESULTS_WITH_CONTENT = 3
MAX_RESULTS_WITHOUT_CONTENT = 5
MAX_BODY_CHARS = 2000
LOCAL_TIMEZONE = "Asia/Bangkok"

URL_PATTERN = re.compile(r"https?://[^\s<>]+", re.IGNORECASE)

FOOTER_PATTERN = re.compile(
    r"^(?:unsubscribe|manage (?:email )?preferences|"
    r"view (?:this email )?in (?:your )?browser|"
    r"follow us(?: on)?|connect with us|privacy policy|"
    r"ยกเลิกรับข่าวสาร|จัดการการตั้งค่าอีเมล|"
    r"ดูอีเมลนี้ในเบราว์เซอร์)\b",
    re.IGNORECASE,
)


class GmailReader:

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
                "gmail",
                "v1",
                credentials=credentials,
                cache_discovery=False,
            )

            return self.service

    def execute_request(self, request_factory):

        try:
            return request_factory(self.get_service()).execute()
        except RefreshError:
            return request_factory(
                self.get_service(force_reauthorize=True)
            ).execute()

    @staticmethod
    def build_query(period, unread_only):
        """Gmail search for the Inbox, limited to the period's local dates."""
        query_parts = ["in:inbox"]

        if unread_only:
            query_parts.append("is:unread")

        if period == "latest":
            return " ".join(query_parts)

        try:
            local_timezone = ZoneInfo(LOCAL_TIMEZONE)
        except ZoneInfoNotFoundError as error:
            raise ValueError("Unknown IANA timezone") from error

        today = datetime.now(local_timezone).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

        if period == "today":
            start, end = today, today + timedelta(days=1)
        elif period == "yesterday":
            start, end = today - timedelta(days=1), today
        elif period == "this_week":
            start = today - timedelta(days=today.weekday())
            end = start + timedelta(days=7)
        else:
            raise ValueError(
                "period must be latest, today, yesterday, or this_week"
            )

        query_parts.extend([
            f"after:{int(start.timestamp())}",
            f"before:{int(end.timestamp())}",
        ])
        return " ".join(query_parts)

    def read_emails(self, period, read_content, unread_only):

        gmail_query = self.build_query(period, unread_only)
        # Fixed counts keep the result inside the local model's context.
        if period == "latest":
            max_results = 1
        elif read_content:
            max_results = MAX_RESULTS_WITH_CONTENT
        else:
            max_results = MAX_RESULTS_WITHOUT_CONTENT

        search_result = self.execute_request(
            lambda service: service.users()
            .messages()
            .list(
                userId="me",
                q=gmail_query,
                maxResults=max_results,
            )
        )

        emails = [
            self.get_message(
                target["id"],
                include_body=read_content,
                body_limit=MAX_BODY_CHARS,
            )
            for target in search_result.get("messages", [])
        ]

        return {
            "returned_count": len(emails),
            "truncated": bool(search_result.get("nextPageToken")),
            "emails": emails,
        }

    def get_message(self, message_id, include_body, body_limit):

        if not include_body:
            result = self.execute_request(
                lambda service: service.users()
                .messages()
                .get(
                    userId="me",
                    id=message_id,
                    format="metadata",
                    metadataHeaders=[
                        "From",
                        "To",
                        "Subject",
                        "Date",
                    ],
                )
            )
            headers = self.get_headers(result)

            return self.build_email_result(
                result,
                headers,
                body=None,
                body_truncated=False,
            )

        result = self.execute_request(
            lambda service: service.users()
            .messages()
            .get(
                userId="me",
                id=message_id,
                format="raw",
            )
        )
        raw = result.get("raw", "")

        if not raw:
            raise ValueError("Gmail message did not include raw content")

        raw += "=" * (-len(raw) % 4)
        message = BytesParser(policy=policy.default).parsebytes(
            base64.urlsafe_b64decode(raw)
        )
        body = ""
        body_part = message.get_body(preferencelist=("plain", "html"))

        if body_part is not None:
            body = body_part.get_content()

            if isinstance(body, bytes):
                body = body.decode("utf-8", errors="replace")

        body = self.clean_body(body)
        body, body_truncated = self.truncate_body(
            body,
            max(0, body_limit),
        )
        headers = {
            "from": str(message.get("From", "")),
            "to": str(message.get("To", "")),
            "subject": str(message.get("Subject", "")),
            "date": str(message.get("Date", "")),
        }

        return self.build_email_result(
            result,
            headers,
            body=body,
            body_truncated=body_truncated,
        )

    def get_headers(self, result):

        headers = {}

        for header in result.get("payload", {}).get("headers", []):
            name = header.get("name", "").lower()

            if name:
                headers[name] = header.get("value", "")

        return headers

    def build_email_result(
        self,
        result,
        headers,
        body,
        body_truncated,
    ):

        email = {
            "from": headers.get("from", ""),
            "to": headers.get("to", ""),
            "subject": headers.get("subject", ""),
            "date": headers.get("date", ""),
            "read_status": (
                "unread"
                if "UNREAD" in result.get("labelIds", [])
                else "read"
            ),
        }

        if body is not None:
            email["body"] = body
            email["body_truncated"] = body_truncated

        return email

    def clean_body(self, body):

        if not isinstance(body, str):
            return ""

        body = re.sub(
            r"<(script|style)\b[^>]*>.*?</\1>",
            " ",
            body,
            flags=re.IGNORECASE | re.DOTALL,
        )
        body = re.sub(r"<[^>]+>", " ", body)
        body = html.unescape(body)
        # Links are never spoken and cost the local model many tokens.
        body = URL_PATTERN.sub(" ", body)
        body = "".join(
            character
            for character in body
            if character in "\n\t" or ord(character) >= 32
        )

        cleaned_lines = []
        seen_lines = set()

        for raw_line in body.splitlines():
            line = re.sub(r"[ \t]+", " ", raw_line).strip()

            if not line or FOOTER_PATTERN.match(line):
                continue

            identity = line.casefold()

            if len(identity) >= 20 and identity in seen_lines:
                continue

            if len(identity) >= 20:
                seen_lines.add(identity)

            cleaned_lines.append(line)

        return "\n".join(cleaned_lines).strip()

    def truncate_body(self, body, limit):

        if len(body) <= limit:
            return body, False

        if limit <= 0:
            return "", bool(body)

        marker = "\n[content omitted]\n"

        if limit <= len(marker):
            return body[:limit], True

        available = limit - len(marker)
        head_size = int(available * 0.7)
        tail_size = available - head_size

        return (
            body[:head_size].rstrip()
            + marker
            + body[-tail_size:].lstrip(),
            True,
        )
