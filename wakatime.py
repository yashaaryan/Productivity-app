import argparse
import datetime
import json
import logging
import os
import sys
import time
from typing import List, Dict, Any, Optional

import requests

LOG = logging.getLogger("wakatime_ingest")


def get_summaries(api_key: str, start: str, end: str, timeout: int = 30) -> List[Dict[str, Any]]:
    """
    Call WakaTime summaries API for a date range using the provided API key.
    Returns list of day-summary objects (the "data" array from the API).
    """
    url = "https://wakatime.com/api/v1/users/current/summaries"
    params = {"start": start, "end": end}
    # WakaTime uses Basic auth with api_key as username and empty password
    LOG.debug("Requesting WakaTime summaries %s -> %s", start, end)
    resp = requests.get(url, params=params, auth=(api_key, ""), timeout=timeout)
    resp.raise_for_status()
    j = resp.json()
    return j.get("data", [])


def post_to_ingest(ingest_url: str, payload: Any, token: Optional[str] = None, retries: int = 3, backoff: float = 1.0):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = json.dumps(payload, default=str)
    for attempt in range(1, retries + 1):
        try:
            LOG.debug("POST to %s (attempt %d)", ingest_url, attempt)
            r = requests.post(ingest_url, data=body, headers=headers, timeout=60)
            r.raise_for_status()
            LOG.info("Ingest succeeded (status %d)", r.status_code)
            return r
        except Exception as e:
            LOG.warning("Ingest attempt %d failed: %s", attempt, e)
            if attempt < retries:
                time.sleep(backoff * attempt)
            else:
                raise


def load_api_keys(path: str) -> List[str]:
    keys = []
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            keys.append(line)
    return keys


def sanitize_api_key(k: str) -> str:
    # Mask for logs
    if not k:
        return ""
    return k[:4] + ("*" * max(0, len(k) - 8)) + k[-4:]


def build_payload_for_user(api_key: str, summaries: List[Dict[str, Any]], source_tag: str = "wakatime") -> Dict[str, Any]:
    """
    Build an ingest payload. You can adapt this shape to match your API / data warehouse schema.
    We include a small metadata envelope plus the raw summaries array.
    """
    payload = {
        "source": source_tag,
        "collected_at": datetime.datetime.utcnow().isoformat() + "Z",
        "wakatime_key_masked": sanitize_api_key(api_key),
        "count_days": len(summaries),
        "summaries": summaries,
    }
    return payload


def parse_args():
    p = argparse.ArgumentParser(description="Fetch WakaTime summaries and push to ingest API.")
    p.add_argument("--api-key", help="Single WakaTime API key (personal).")
    p.add_argument("--keys-file", help="File with one API key per line (use to pull many users).")
    p.add_argument("--start", help="Start date (YYYY-MM-DD). Defaults to 7 days ago.", default=None)
    p.add_argument("--end", help="End date (YYYY-MM-DD). Defaults to today.", default=None)
    p.add_argument("--ingest-url", help="Your ingest API URL (required to push).", required=True)
    p.add_argument("--ingest-token", help="Optional bearer token for ingest API.", default=None)
    p.add_argument("--dry-run", action="store_true", help="Fetch data but do not POST to ingest URL.")
    p.add_argument("--verbose", "-v", action="count", default=0)
    return p.parse_args()


def main():
    args = parse_args()
    lvl = logging.WARNING
    if args.verbose >= 2:
        lvl = logging.DEBUG
    elif args.verbose == 1:
        lvl = logging.INFO
    logging.basicConfig(level=lvl, format="%(asctime)s %(levelname)s %(message)s")

    # date defaults
    today = datetime.date.today()
    end_date = datetime.date.fromisoformat(args.end) if args.end else today
    start_date = datetime.date.fromisoformat(args.start) if args.start else (end_date - datetime.timedelta(days=7))
    start = start_date.isoformat()
    end = end_date.isoformat()

    keys: List[str] = []
    if args.api_key:
        keys = [args.api_key]
    elif args.keys_file:
        keys = load_api_keys(args.keys_file)
    else:
        LOG.error("Either --api-key or --keys-file must be provided.")
        sys.exit(2)

    LOG.info("Preparing to pull WakaTime summaries for %d API key(s) from %s to %s", len(keys), start, end)

    for api_key in keys:
        try:
            LOG.info("Fetching summaries for key %s", sanitize_api_key(api_key))
            summaries = get_summaries(api_key, start, end)
            LOG.info("Fetched %d day(s) for key %s", len(summaries), sanitize_api_key(api_key))

            payload = build_payload_for_user(api_key, summaries)

            if args.dry_run:
                # Print short summary
                print(json.dumps({"key": sanitize_api_key(api_key), "count_days": len(summaries)}, indent=2))
                continue

            # Post payload
            post_to_ingest(args.ingest_url, payload, token=args.ingest_token)
        except requests.HTTPError as he:
            LOG.error("HTTP error for key %s: %s", sanitize_api_key(api_key), he)
        except Exception as e:
            LOG.exception("Failed for key %s: %s", sanitize_api_key(api_key), e)


if __name__ == "__main__":
    main()import argparse
import datetime
import json
import logging
import os
import sys
import time
from typing import List, Dict, Any, Optional

import requests

LOG = logging.getLogger("wakatime_ingest")


def get_summaries(api_key: str, start: str, end: str, timeout: int = 30) -> List[Dict[str, Any]]:
    """
    Call WakaTime summaries API for a date range using the provided API key.
    Returns list of day-summary objects (the "data" array from the API).
    """
    url = "https://wakatime.com/api/v1/users/current/summaries"
    params = {"start": start, "end": end}
    # WakaTime uses Basic auth with api_key as username and empty password
    LOG.debug("Requesting WakaTime summaries %s -> %s", start, end)
    resp = requests.get(url, params=params, auth=(api_key, ""), timeout=timeout)
    resp.raise_for_status()
    j = resp.json()
    return j.get("data", [])


def post_to_ingest(ingest_url: str, payload: Any, token: Optional[str] = None, retries: int = 3, backoff: float = 1.0):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = json.dumps(payload, default=str)
    for attempt in range(1, retries + 1):
        try:
            LOG.debug("POST to %s (attempt %d)", ingest_url, attempt)
            r = requests.post(ingest_url, data=body, headers=headers, timeout=60)
            r.raise_for_status()
            LOG.info("Ingest succeeded (status %d)", r.status_code)
            return r
        except Exception as e:
            LOG.warning("Ingest attempt %d failed: %s", attempt, e)
            if attempt < retries:
                time.sleep(backoff * attempt)
            else:
                raise


def load_api_keys(path: str) -> List[str]:
    keys = []
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            keys.append(line)
    return keys


def sanitize_api_key(k: str) -> str:
    # Mask for logs
    if not k:
        return ""
    return k[:4] + ("*" * max(0, len(k) - 8)) + k[-4:]


def build_payload_for_user(api_key: str, summaries: List[Dict[str, Any]], source_tag: str = "wakatime") -> Dict[str, Any]:
    """
    Build an ingest payload. You can adapt this shape to match your API / data warehouse schema.
    We include a small metadata envelope plus the raw summaries array.
    """
    payload = {
        "source": source_tag,
        "collected_at": datetime.datetime.utcnow().isoformat() + "Z",
        "wakatime_key_masked": sanitize_api_key(api_key),
        "count_days": len(summaries),
        "summaries": summaries,
    }
    return payload


def parse_args():
    p = argparse.ArgumentParser(description="Fetch WakaTime summaries and push to ingest API.")
    p.add_argument("--api-key", help="Single WakaTime API key (personal).")
    p.add_argument("--keys-file", help="File with one API key per line (use to pull many users).")
    p.add_argument("--start", help="Start date (YYYY-MM-DD). Defaults to 7 days ago.", default=None)
    p.add_argument("--end", help="End date (YYYY-MM-DD). Defaults to today.", default=None)
    p.add_argument("--ingest-url", help="Your ingest API URL (required to push).", required=True)
    p.add_argument("--ingest-token", help="Optional bearer token for ingest API.", default=None)
    p.add_argument("--dry-run", action="store_true", help="Fetch data but do not POST to ingest URL.")
    p.add_argument("--verbose", "-v", action="count", default=0)
    return p.parse_args()


def main():
    args = parse_args()
    lvl = logging.WARNING
    if args.verbose >= 2:
        lvl = logging.DEBUG
    elif args.verbose == 1:
        lvl = logging.INFO
    logging.basicConfig(level=lvl, format="%(asctime)s %(levelname)s %(message)s")

    # date defaults
    today = datetime.date.today()
    end_date = datetime.date.fromisoformat(args.end) if args.end else today
    start_date = datetime.date.fromisoformat(args.start) if args.start else (end_date - datetime.timedelta(days=7))
    start = start_date.isoformat()
    end = end_date.isoformat()

    keys: List[str] = []
    if args.api_key:
        keys = [args.api_key]
    elif args.keys_file:
        keys = load_api_keys(args.keys_file)
    else:
        LOG.error("Either --api-key or --keys-file must be provided.")
        sys.exit(2)

    LOG.info("Preparing to pull WakaTime summaries for %d API key(s) from %s to %s", len(keys), start, end)

    for api_key in keys:
        try:
            LOG.info("Fetching summaries for key %s", sanitize_api_key(api_key))
            summaries = get_summaries(api_key, start, end)
            LOG.info("Fetched %d day(s) for key %s", len(summaries), sanitize_api_key(api_key))

            payload = build_payload_for_user(api_key, summaries)

            if args.dry_run:
                # Print short summary
                print(json.dumps({"key": sanitize_api_key(api_key), "count_days": len(summaries)}, indent=2))
                continue

            # Post payload
            post_to_ingest(args.ingest_url, payload, token=args.ingest_token)
        except requests.HTTPError as he:
            LOG.error("HTTP error for key %s: %s", sanitize_api_key(api_key), he)
        except Exception as e:
            LOG.exception("Failed for key %s: %s", sanitize_api_key(api_key), e)


if __name__ == "__main__":
    main()