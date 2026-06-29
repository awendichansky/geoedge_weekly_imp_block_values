#!/usr/bin/env python3
"""Request weekly GeoEdge impressions reports for configured policy keys."""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from dataclasses import dataclass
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


@dataclass(frozen=True)
class GeoEdgeAccount:
    name: str
    username: str
    password: str
    policy_keys: list[str]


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


def validate_non_empty_string(account_index: int, raw_account: dict[str, Any], field_name: str) -> str:
    value = raw_account.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise GeoEdgeAutomationError(
            f"GEOEDGE_ACCOUNTS account #{account_index} must include a non-empty {field_name!r} string"
        )
    return value.strip()


def validate_policy_keys(account_index: int, account_name: str, raw_account: dict[str, Any]) -> list[str]:
    policy_keys = raw_account.get("policy_keys")
    if not isinstance(policy_keys, list) or not policy_keys:
        raise GeoEdgeAutomationError(
            f"GEOEDGE_ACCOUNTS account #{account_index} ({account_name}) must include "
            "a non-empty 'policy_keys' list"
        )

    normalized_keys: list[str] = []
    for policy_index, policy_key in enumerate(policy_keys, start=1):
        if not isinstance(policy_key, str) or not policy_key.strip():
            raise GeoEdgeAutomationError(
                f"GEOEDGE_ACCOUNTS account #{account_index} ({account_name}) policy_keys[{policy_index}] "
                "must be a non-empty string"
            )
        normalized_keys.append(policy_key.strip())

    return normalized_keys


def get_accounts() -> list[GeoEdgeAccount]:
    raw_accounts = required_env("GEOEDGE_ACCOUNTS")
    try:
        parsed_accounts = json.loads(raw_accounts)
    except json.JSONDecodeError as exc:
        raise GeoEdgeAutomationError(
            f"GEOEDGE_ACCOUNTS must be valid JSON: {exc.msg} at line {exc.lineno}, column {exc.colno}"
        ) from exc

    if not isinstance(parsed_accounts, list) or not parsed_accounts:
        raise GeoEdgeAutomationError("GEOEDGE_ACCOUNTS must be a non-empty JSON array of account objects")

    accounts: list[GeoEdgeAccount] = []
    for account_index, raw_account in enumerate(parsed_accounts, start=1):
        if not isinstance(raw_account, dict):
            raise GeoEdgeAutomationError(
                f"GEOEDGE_ACCOUNTS account #{account_index} must be a JSON object"
            )

        name = validate_non_empty_string(account_index, raw_account, "name")
        username = validate_non_empty_string(account_index, raw_account, "username")
        password = validate_non_empty_string(account_index, raw_account, "password")
        policy_keys = validate_policy_keys(account_index, name, raw_account)

        accounts.append(
            GeoEdgeAccount(
                name=name,
                username=username,
                password=password,
                policy_keys=policy_keys,
            )
        )

    return accounts


def rolling_weekly_dates(today: date | None = None) -> tuple[str, str]:
    end_date = today or date.today()
    start_date = end_date - timedelta(days=7)
    return start_date.isoformat(), end_date.isoformat()


def login(session: requests.Session, account_name: str, username: str, password: str) -> str:
    logging.info("Authenticating account %s to GeoEdge API", account_name)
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
        raise GeoEdgeAutomationError(f"Account {account_name} authentication failed with HTTP 401")

    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        raise GeoEdgeAutomationError(
            f"Account {account_name} authentication failed with HTTP {response.status_code}: {response.text}"
        ) from exc

    payload = response.json()
    access_token = payload.get("access_token")
    if not access_token:
        raise GeoEdgeAutomationError(
            f"Account {account_name} authentication response did not include access_token"
        )

    logging.info("Account %s authentication succeeded", account_name)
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
    account_name: str,
    policy_key: str,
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
            logging.exception(
                "Account %s policy %s request failed before receiving a response: %s",
                account_name,
                policy_key,
                exc,
            )
            return False

        if response.status_code in (200, 201, 202):
            logging.info(
                "Account %s policy %s report request succeeded with HTTP %s",
                account_name,
                policy_key,
                response.status_code,
            )
            return True

        if response.status_code == 429:
            if attempt > MAX_429_RETRIES:
                logging.error(
                    "Account %s policy %s exhausted 429 retries: %s",
                    account_name,
                    policy_key,
                    response.text,
                )
                return False

            delay = retry_delay_seconds(response, attempt)
            logging.warning(
                "Account %s policy %s hit rate limit on attempt %s/%s; retrying in %s seconds",
                account_name,
                policy_key,
                attempt,
                MAX_429_RETRIES + 1,
                delay,
            )
            time.sleep(delay)
            continue

        if response.status_code == 400:
            logging.error(
                "Account %s policy %s failed with HTTP 400 bad request: %s",
                account_name,
                policy_key,
                response.text,
            )
            return False

        if response.status_code == 401:
            logging.error(
                "Account %s policy %s failed with HTTP 401 unauthorized; check credentials/token",
                account_name,
                policy_key,
            )
            return False

        logging.error(
            "Account %s policy %s failed with unexpected HTTP %s: %s",
            account_name,
            policy_key,
            response.status_code,
            response.text,
        )
        return False

    return False


def main() -> int:
    configure_logging()

    try:
        accounts = get_accounts()
        recipient_email = os.getenv("REPORT_RECIPIENT_EMAIL", DEFAULT_REPORT_RECIPIENT_EMAIL).strip()
        if not recipient_email:
            recipient_email = DEFAULT_REPORT_RECIPIENT_EMAIL

        from_date, to_date = rolling_weekly_dates()
        logging.info("Requesting impressions reports from %s to %s", from_date, to_date)

        failed_policy_labels: list[str] = []
        for account_index, account in enumerate(accounts, start=1):
            logging.info(
                "Processing account %s (%s/%s) with %s policy key(s)",
                account.name,
                account_index,
                len(accounts),
                len(account.policy_keys),
            )

            with requests.Session() as session:
                try:
                    access_token = login(session, account.name, account.username, account.password)
                except GeoEdgeAutomationError as exc:
                    logging.error("%s", exc)
                    failed_policy_labels.extend(
                        f"{account.name}:{policy_key}" for policy_key in account.policy_keys
                    )
                    continue

                for policy_index, policy_key in enumerate(account.policy_keys, start=1):
                    logging.info(
                        "Requesting report for account %s policy %s (%s/%s)",
                        account.name,
                        policy_key,
                        policy_index,
                        len(account.policy_keys),
                    )
                    succeeded = post_report(
                        session=session,
                        access_token=access_token,
                        account_name=account.name,
                        policy_key=policy_key,
                        from_date=from_date,
                        to_date=to_date,
                        recipient_email=recipient_email,
                    )
                    if not succeeded:
                        failed_policy_labels.append(f"{account.name}:{policy_key}")

                    if policy_index < len(account.policy_keys):
                        time.sleep(DELAY_BETWEEN_POLICIES_SECONDS)

            if account_index < len(accounts):
                time.sleep(DELAY_BETWEEN_POLICIES_SECONDS)

        if failed_policy_labels:
            logging.error("Failed account/policy pairs: %s", ", ".join(failed_policy_labels))
            return 1

        logging.info("All account policy report requests completed successfully")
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
