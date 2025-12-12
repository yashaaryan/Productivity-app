# teams_meeting_minutes.py
# pip install msal pandas python-dateutil

import msal
import requests
import pandas as pd
from datetime import datetime
from urllib.parse import urlencode

from config import (
    TENANT_ID,
    CLIENT_ID,
    CLIENT_SECRET,
    ORGANIZER_USER_ID,
    DATE_FROM,
    DATE_TO,
    AUTHORITY,
    SCOPE,
    GRAPH_BASE,
)


def get_token():
    app = msal.ConfidentialClientApplication(
        CLIENT_ID,
        authority=AUTHORITY,
        client_credential=CLIENT_SECRET
    )
    result = app.acquire_token_silent(SCOPE, account=None) or app.acquire_token_for_client(SCOPE)
    if "access_token" not in result:
        raise SystemExit(f"Auth failed: {result.get('error_description')}")
    return result["access_token"]


def gget(url, token, params=None):
    headers = {"Authorization": f"Bearer {token}"}
    resp = requests.get(url, headers=headers, params=params)
    resp.raise_for_status()
    return resp.json()


def list_meetings_for_organizer(token):
    # Filter by date range
    flt = f"startDateTime ge {DATE_FROM} and endDateTime le {DATE_TO}"
    params = {"$filter": flt, "$top": "50"}
    url = f"{GRAPH_BASE}/users/{ORGANIZER_USER_ID}/onlineMeetings"

    meetings = []
    while True:
        data = gget(url, token, params)
        meetings.extend(data.get("value", []))
        next_link = data.get("@odata.nextLink")
        if not next_link:
            break
        url = next_link
        params = None  # nextLink already includes query
    return meetings


def list_attendance_reports(token, meeting_id):
    url = f"{GRAPH_BASE}/users/{ORGANIZER_USER_ID}/onlineMeetings/{meeting_id}/attendanceReports"
    data = gget(url, token)
    return data.get("value", [])


def get_report_with_records(token, meeting_id, report_id):
    url = f"{GRAPH_BASE}/users/{ORGANIZER_USER_ID}/onlineMeetings/{meeting_id}/attendanceReports/{report_id}"
    params = {"$expand": "attendanceRecords"}
    return gget(url, token, params=params)


def main():
    token = get_token()

    print("Listing meetings...")
    meetings = list_meetings_for_organizer(token)
    print(f"Found {len(meetings)} meetings between {DATE_FROM} and {DATE_TO}")

    by_user_seconds = {}

    for m in meetings:
        mid = m["id"]
        subject = m.get("subject", "")
        print(f"Processing meeting: {subject} ({mid})")
        reports = list_attendance_reports(token, mid)
        for rep in reports:
            rid = rep["id"]
            full = get_report_with_records(token, mid, rid)
            for rec in full.get("attendanceRecords", []):
                # Try best-effort to identify user
                email = rec.get("emailAddress")
                identity = rec.get("identity", {}).get("user", {})
                name = identity.get("displayName")
                upn = identity.get("id")
                user_key = email or upn or name or "UNKNOWN"

                intervals = rec.get("attendanceIntervals", [])
                total_sec = sum(int(i.get("durationInSeconds", 0)) for i in intervals)
                by_user_seconds[user_key] = by_user_seconds.get(user_key, 0) + total_sec

    # Build DataFrame of minutes in meetings
    rows = [
        {"User": user, "MinutesInMeetings": round(sec / 60.0, 1)}
        for user, sec in by_user_seconds.items()
    ]
    df = pd.DataFrame(rows).sort_values("MinutesInMeetings", ascending=False)
    print(df)

    df.to_csv("teams_meeting_minutes_by_user.csv", index=False)
    print("Saved to teams_meeting_minutes_by_user.csv")


if __name__ == "__main__":
    main()