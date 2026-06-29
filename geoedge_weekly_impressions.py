#!/usr/bin/env python3
"""Request weekly GeoEdge impressions reports for configured policy keys."""

from __future__ import annotations

import logging
import os
import sys
import time
from datetime import date, timedelta
from typing import Any

import requests


API_BASE_URL = "https://api-rum.geoedge.com"
AUTH_URL = f"{API_BASE_URL}/api/auth/login"
REPORT_URL = f"{API_BASE_URL}/api/rum/summary"
DEFAULT_REPORT_RECIPIENT_EMAIL = "ariel.wendichansky@geoedge.com"
REQUEST_TIMEOUT_SECONDS = 30
MAX_429_RETRIES = 3
DELAY_BETWEEN_POLICIES_SECONDS = 5


class GeoEdgeAutomationError(Exception):
    """Raised when the automation cannot continue safely."""


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler("geoedge_weekly_impressions.log"),
        ],
    )


def required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise GeoEdgeAutomationError(f"Missing required environment variable: {name}")
    return value


def get_policy_keys() -> list[str]:
    raw_keys = required_env("GEOEDGE_POLICY_KEYS")
    keys = [key.strip() for key in raw_keys.split(",") if key.strip()]
    if not keys:
        raise GeoEdgeAutomationError("GEOEDGE_POLICY_KEYS must contain at least one policy key")
    return keys


def rolling_weekly_dates(today: date | None = None) -> tuple[str, str]:
    end_date = today or date.today()
    start_date = end_date - timedelta(days=7)
    return start_date.isoformat(), end_date.isoformat()


def login(session: requests.Session, username: str, password: str) -> str:
    logging.info("Authenticating to GeoEdge API")
    response = session.post(
        AUTH_URL,
        json={
            "grant_type": "password",
            "username": username,
            "password": password,
        },
        timeout=REQUEST_TIMEOUT_SECONDS,
    )

    if response.status_code == 401:
        raise GeoEdgeAutomationError("Authentication failed with HTTP 401")

    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        raise GeoEdgeAutomationError(
            f"Authentication failed with HTTP {response.status_code}: {response.text}"
        ) from exc

    payload = response.json()
    access_token = payload.get("access_token")
    if not access_token:
        raise GeoEdgeAutomationError("Authentication response did not include access_token")

    logging.info("Authentication succeeded")
    return access_token


def retry_delay_seconds(response: requests.Response, attempt: int) -> int:
    retry_after = response.headers.get("Retry-After")
    if retry_after:
        try:
            return max(1, int(retry_after))
        except ValueError:
            logging.warning("Ignoring non-numeric Retry-After header: %s", retry_after)

    return 60 * attempt


def post_report(
    session: requests.Session,
    access_token: str,
    policy_key: str,
    policy_label: str,
    from_date: str,
    to_date: str,
    recipient_email: str,
) -> bool:
    headers = {"Authorization": f"Bearer {access_token}"}
    payload: dict[str, Any] = {
        "key": policy_key,
        "fromDate": from_date,
        "toDate": to_date,
        "email": recipient_email,
        "callbackUrl": "",
        "reportType": "impressions",
        "contentOutput": "json",
    }

    for attempt in range(1, MAX_429_RETRIES + 2):
        try:
            response = session.post(
                REPORT_URL,
                json=payload,
                headers=headers,
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
        except requests.RequestException as exc:
            logging.exception("%s request failed before receiving a response: %s", policy_label, exc)
            return False

        if response.status_code in (200, 201, 202):
            logging.info("%s report request succeeded with HTTP %s", policy_label, response.status_code)
            return True

        if response.status_code == 429:
            if attempt > MAX_429_RETRIES:
                logging.error("%s exhausted 429 retries: %s", policy_label, response.text)
                return False

            delay = retry_delay_seconds(response, attempt)
            logging.warning(
                "%s hit rate limit on attempt %s/%s; retrying in %s seconds",
                policy_label,
                attempt,
                MAX_429_RETRIES + 1,
                delay,
            )
            time.sleep(delay)
            continue

        if response.status_code == 400:
            logging.error("%s failed with HTTP 400 bad request: %s", policy_label, response.text)
            return False

        if response.status_code == 401:
            logging.error("%s failed with HTTP 401 unauthorized; check credentials/token", policy_label)
            return False

        logging.error(
            "%s failed with unexpected HTTP %s: %s",
            policy_label,
            response.status_code,
            response.text,
        )
        return False

    return False


def main() -> int:
    configure_logging()

    try:
        username = required_env("GEOEDGE_API_USERNAME")
        password = required_env("GEOEDGE_API_PASSWORD")
        policy_keys = get_policy_keys()
        recipient_email = os.getenv("REPORT_RECIPIENT_EMAIL", DEFAULT_REPORT_RECIPIENT_EMAIL).strip()
        if not recipient_email:
            recipient_email = DEFAULT_REPORT_RECIPIENT_EMAIL

        from_date, to_date = rolling_weekly_dates()
        logging.info("Requesting impressions reports from %s to %s", from_date, to_date)

        with requests.Session() as session:
            access_token = login(session, username, password)
            failed_policy_labels: list[str] = []

            for index, policy_key in enumerate(policy_keys, start=1):
                policy_label = f"Policy {index}/{len(policy_keys)}"
                logging.info("Requesting report for %s", policy_label)
                succeeded = post_report(
                    session=session,
                    access_token=access_token,
                    policy_key=policy_key,
                    policy_label=policy_label,
                    from_date=from_date,
                    to_date=to_date,
                    recipient_email=recipient_email,
                )
                if not succeeded:
                    failed_policy_labels.append(policy_label)

                if index < len(policy_keys):
                    time.sleep(DELAY_BETWEEN_POLICIES_SECONDS)

        if failed_policy_labels:
            logging.error("Failed policies: %s", ", ".join(failed_policy_labels))
            return 1

        logging.info("All policy report requests completed successfully")
        return 0
    except GeoEdgeAutomationError as exc:
        logging.error("%s", exc)
        return 1
    except requests.RequestException as exc:
        logging.exception("GeoEdge API request failed unexpectedly: %s", exc)
        return 1
    except Exception as exc:
        logging.exception("Unexpected automation error: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
