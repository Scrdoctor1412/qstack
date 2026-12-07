"""Read a single Redmine issue into a local, data-only record."""
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .repository import LqhError

MAX_RESPONSE_BYTES = 2_000_000


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def normalize(payload, issue_id):
    issue = payload.get("issue") if isinstance(payload, dict) else None
    if not isinstance(issue, dict) or issue.get("id") != issue_id:
        raise LqhError("Redmine response has the wrong issue ID")
    subject = issue.get("subject")
    if not isinstance(subject, str) or not subject.strip():
        raise LqhError("Redmine issue is missing a subject")
    notes = [
        {"id": journal.get("id"), "notes": journal["notes"]}
        for journal in issue.get("journals") or []
        if isinstance(journal, dict) and isinstance(journal.get("notes"), str)
        and journal["notes"].strip()
    ]
    return {
        "kind": "redmine",
        "id": issue_id,
        "title": subject,
        "description": issue.get("description") or "",
        "notes": notes,
        "updated_on": issue.get("updated_on"),
        "custom_fields": issue.get("custom_fields") or [],
        "attachment_names": [
            attachment["filename"] for attachment in issue.get("attachments") or []
            if isinstance(attachment, dict) and isinstance(attachment.get("filename"), str)
        ],
    }


def fetch(issue_id):
    base = os.environ.get("LQH_REDMINE_URL", "").strip().rstrip("/")
    key = os.environ.get("LQH_REDMINE_API_KEY", "")
    parsed = urlsplit(base)
    if (
        parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
        or parsed.password is not None or parsed.query or parsed.fragment or not key
    ):
        raise LqhError("Set LQH_REDMINE_URL to the HTTPS base URL and set LQH_REDMINE_API_KEY locally")
    url = f"{base}/issues/{issue_id}.json?include=journals,attachments"
    request = Request(url, headers={"X-Redmine-API-Key": key, "Accept": "application/json"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=20) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        raise LqhError(f"Redmine returned HTTP {exc.code}. Verify URL, API access and issue ID") from None
    except (URLError, TimeoutError):
        raise LqhError("Could not reach Redmine. An exported issue JSON also works") from None
    if len(raw) > MAX_RESPONSE_BYTES:
        raise LqhError("Redmine response exceeds the 2 MB local intake limit")
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, ValueError):
        raise LqhError("Redmine returned an invalid JSON response") from None
    return normalize(payload, issue_id)
