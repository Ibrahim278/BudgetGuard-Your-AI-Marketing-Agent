"""Pull ad results from Meta and Google Ads, read-only.

Each sync returns one settled total per ad and market over a trailing window. Days
newer than the settling period are skipped, because platforms keep revising them
and the planner must not fund an ad on numbers that are still moving. Platforms
don't report things like returns, so the protected metric is uploaded by CSV and
is kept when the next sync updates spend and outcomes.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
from datetime import date, timedelta
from typing import Any

import httpx
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

META_VERSION = os.environ.get("META_API_VERSION", "v26.0")
GOOGLE_VERSION = os.environ.get("GOOGLE_ADS_API_VERSION", "v26")
TOKEN_URL = "https://oauth2.googleapis.com/token"
MAX_PAGES = 40


class ConnectorError(RuntimeError):
    """Message is safe to show: it never contains a credential."""


# -- credential storage -------------------------------------------------------
def _fernet() -> Fernet:
    secret = os.environ.get("SPENDGUARD_SECRET_KEY", "")
    if not secret:
        if os.environ.get("VERCEL") or os.environ.get("DATABASE_URL"):
            raise ConnectorError("Set SPENDGUARD_SECRET_KEY on the server before saving ad platform credentials.")
        from .db import data_dir

        path = data_dir() / "secret.key"
        if not path.exists():
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(Fernet.generate_key().decode())
        secret = path.read_text().strip()
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        raise ConnectorError("The saved credential can't be read with this server's key. Reconnect the account.") from None


# -- validation ---------------------------------------------------------------
def clean_config(provider: str, config: dict, secret: str) -> dict:
    days = int(config.get("window_days") or 30)
    settle = int(config.get("settle_days") or 7)
    if not 1 <= days <= 90 or not 0 <= settle <= 60:
        raise ConnectorError("Use a window of 1 to 90 days and a settling period of 0 to 60 days.")
    out: dict[str, Any] = {"window_days": days, "settle_days": settle}
    if provider == "simulated":
        return out
    if not secret:
        raise ConnectorError("Add a credential for this account.")
    account = re.sub(r"[^0-9]", "", str(config.get("account_id") or ""))
    if not account:
        raise ConnectorError("Enter the ad account ID.")
    out["account_id"] = account
    if provider == "meta":
        action = str(config.get("action_type") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_.]{2,120}", action):
            raise ConnectorError("Enter the Meta action type to count, such as purchase.")
        out["action_type"] = action
    else:
        manager = re.sub(r"[^0-9]", "", str(config.get("manager_id") or ""))
        if manager:
            out["manager_id"] = manager
        try:
            key = json.loads(secret)
            assert key["client_email"] and key["private_key"]
        except (ValueError, KeyError, TypeError, AssertionError):
            raise ConnectorError("Paste the full service account JSON key.") from None
    return out


def window(config: dict, today: date | None = None) -> tuple[date, date]:
    end = (today or date.today()) - timedelta(days=config["settle_days"])
    return end - timedelta(days=config["window_days"] - 1), end


# -- providers ----------------------------------------------------------------
def _check(resp: httpx.Response, who: str) -> dict:
    if resp.status_code == 200:
        return resp.json()
    try:
        err = resp.json()
        err = err[0] if isinstance(err, list) else err
        detail = err.get("error")
        msg = detail.get("message") if isinstance(detail, dict) else err.get("error_description") or detail
    except (ValueError, AttributeError, IndexError):
        msg = None
    raise ConnectorError(f"{who} refused the request ({resp.status_code}): {str(msg or 'no details given')[:300]}")


def _meta(config: dict, secret: str, http: httpx.Client) -> list[dict]:
    start, end = window(config)
    params = {
        "level": "ad", "breakdowns": "country", "limit": "200",
        "fields": "ad_id,ad_name,adset_name,account_currency,impressions,clicks,spend,actions",
        "time_range": json.dumps({"since": start.isoformat(), "until": end.isoformat()}),
    }
    out = []
    for _ in range(MAX_PAGES):
        body = _check(http.get(f"https://graph.facebook.com/{META_VERSION}/act_{config['account_id']}/insights",
                               params=params, headers={"Authorization": f"Bearer {secret}"}), "Meta")
        for r in body.get("data", []):
            if r.get("account_currency", "USD") != "USD":
                raise ConnectorError(f"This account reports in {r['account_currency']}. SpendGuard plans in USD only.")
            count = sum(float(a["value"]) for a in r.get("actions", []) if a.get("action_type") == config["action_type"])
            out.append({"ad_name": f"{r['ad_name']} ({r['ad_id']})", "country": r.get("country") or "Unknown", "audience": r.get("adset_name") or "All",
                        "platform": "Meta", "impressions": int(r.get("impressions", 0)), "clicks": int(r.get("clicks", 0)),
                        "spend_usd": round(float(r.get("spend", 0)), 2), "outcomes": int(round(count))})
        after = body.get("paging", {}).get("cursors", {}).get("after")
        if not after or not body.get("paging", {}).get("next"):
            return _combine(out, end)
        params["after"] = after
    raise ConnectorError("This account returned too many rows. Use a shorter window.")


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _google_token(key: dict, http: httpx.Client) -> str:
    iat = int(time.time())
    head = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = _b64(json.dumps({"iss": key["client_email"], "scope": "https://www.googleapis.com/auth/adwords",
                              "aud": TOKEN_URL, "iat": iat, "exp": iat + 3600}).encode())
    try:
        priv = serialization.load_pem_private_key(key["private_key"].encode(), password=None)
        sig = priv.sign(f"{head}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())  # type: ignore[union-attr,call-arg]
    except (ValueError, TypeError, AttributeError):
        raise ConnectorError("The private key in the service account JSON can't be read.") from None
    # always Google's own endpoint, never the token_uri inside the uploaded key
    body = _check(http.post(TOKEN_URL, data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                             "assertion": f"{head}.{claims}.{_b64(sig)}"}), "Google sign-in")
    return body["access_token"]


def _google(config: dict, secret: str, http: httpx.Client) -> list[dict]:
    start, end = window(config)
    headers = {"Authorization": f"Bearer {_google_token(json.loads(secret), http)}"}
    if config.get("manager_id"):
        headers["login-customer-id"] = config["manager_id"]
    query = ("SELECT customer.currency_code, campaign.name, ad_group.name, ad_group_ad.ad.id, ad_group_ad.ad.name, "
             "segments.ad_network_type, metrics.impressions, metrics.clicks, metrics.cost_micros, metrics.conversions "
             f"FROM ad_group_ad WHERE segments.date BETWEEN '{start}' AND '{end}' AND metrics.impressions > 0")
    out, page = [], None
    for _ in range(MAX_PAGES):
        payload = {"query": query, **({"pageToken": page} if page else {})}
        body = _check(http.post(f"https://googleads.googleapis.com/{GOOGLE_VERSION}/customers/{config['account_id']}/googleAds:search",
                                json=payload, headers=headers), "Google Ads")
        for r in body.get("results", []):
            cur = r.get("customer", {}).get("currencyCode", "USD")
            if cur != "USD":
                raise ConnectorError(f"This account reports in {cur}. SpendGuard plans in USD only.")
            ad, m = r["adGroupAd"]["ad"], r.get("metrics", {})
            # ad-level reports carry no country, so the campaign is the market
            out.append({"ad_name": f"{ad.get('name') or r['adGroup']['name']} ({ad['id']})", "country": "All targeted locations",
                        "region": r["campaign"]["name"], "audience": r["adGroup"]["name"], "platform": "Google Ads",
                        "channel": r.get("segments", {}).get("adNetworkType", "").lower(),
                        "impressions": int(m.get("impressions", 0)), "clicks": int(m.get("clicks", 0)),
                        "spend_usd": round(int(m.get("costMicros", 0)) / 1e6, 2), "outcomes": int(round(float(m.get("conversions", 0))))})
        page = body.get("nextPageToken")
        if not page:
            return _combine(out, end)
    raise ConnectorError("This account returned too many rows. Use a shorter window.")


def _simulated(config: dict) -> list[dict]:
    """Made-up numbers for trying the workflow without an ad account. They drift a little every day."""
    _, end = window(config)
    out = []
    for i, (ad, country, rate) in enumerate([("Simulated video", "US", .065), ("Simulated video", "CA", .05),
                                             ("Simulated carousel", "US", .045), ("Simulated still", "US", .03)]):
        wobble = 1 + ((end.toordinal() * (i + 3)) % 11 - 5) / 50
        clicks = int((900 - 120 * i) * wobble)
        out.append({"ad_name": ad, "country": country, "audience": "Simulated audience", "platform": "Simulated",
                    "impressions": clicks * 38, "clicks": clicks, "spend_usd": round(clicks * 0.9, 2), "outcomes": int(clicks * rate)})
    return _combine(out, end)


def _combine(rows: list[dict], end: date) -> list[dict]:
    """Add up rows for the same ad and market, and date them at the end of the settled window."""
    merged: dict[tuple, dict] = {}
    for r in rows:
        r = {k: v for k, v in r.items() if v != ""}
        key = tuple(r.get(k) for k in ("ad_name", "country", "region", "audience", "platform", "channel"))
        if key not in merged:
            merged[key] = r
            continue
        for f in ("impressions", "clicks", "spend_usd", "outcomes"):
            merged[key][f] = round(merged[key][f] + r[f], 2)
    return [{**r, "date": end.isoformat(), "reported_on": date.today().isoformat()} for r in merged.values()]


def fetch(provider: str, config: dict, secret: str, http: httpx.Client | None = None) -> list[dict]:
    if provider == "simulated":
        return _simulated(config)
    own = http is None
    http = http or httpx.Client(timeout=20, follow_redirects=False)
    try:
        return (_meta if provider == "meta" else _google)(config, secret, http)
    except httpx.HTTPError as exc:
        raise ConnectorError(f"Couldn't reach the ad platform ({type(exc).__name__}). Try again.") from None
    except (KeyError, TypeError, ValueError):
        raise ConnectorError("The ad platform sent a response SpendGuard couldn't read.") from None
    finally:
        if own:
            http.close()


def apply_sync(existing: list[dict], fetched: list[dict], connection_id: int) -> tuple[list[dict], dict[str, int]]:
    """Replace this connection's numbers, keeping the caps and limit metric the user supplied."""
    ident = ("ad_name", "country", "region", "audience", "platform", "channel")
    rows = [dict(r) for r in existing]
    index = {tuple(r.get(k) for k in ident): r for r in rows if r.get("_connection") == connection_id}
    seen, counts = set(), {"added": 0, "updated": 0, "quiet": 0}
    for f in fetched:
        key = tuple(f.get(k) for k in ident)
        seen.add(key)
        row = index.get(key)
        if row is None:
            rows.append({**f, "_connection": connection_id})
            counts["added"] += 1
        else:
            row.update(f)
            counts["updated"] += 1
    for key, row in index.items():
        if key not in seen:  # nothing delivered in this window, so old totals no longer describe it
            row.update(impressions=0, clicks=0, spend_usd=0.0, outcomes=0)
            counts["quiet"] += 1
    return rows, counts
