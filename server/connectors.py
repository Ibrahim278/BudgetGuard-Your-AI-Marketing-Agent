"""Pull ad results from Meta and Google Ads into BudgetGuard's upload format.

Each connector returns rows shaped like an uploaded CSV (ad, market, platform,
spend, outcomes), so the unchanged planner can plan them. Credentials are stored
encrypted with SPENDGUARD_SECRET_KEY (a Fernet key); without it, connectors are off.

Guardrail metrics (returns, cancellations, uninstalls) usually live outside ad
platforms, so synced rows carry no guardrail counts: add them with a CSV upload.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Callable

META_VERSION = os.environ.get("META_GRAPH_VERSION", "v24.0")
GOOGLE_ADS_VERSION = os.environ.get("GOOGLE_ADS_API_VERSION", "v26")
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"

HttpFn = Callable[[str, str, dict, bytes | None], dict]


class ConnectorError(RuntimeError):
    pass


def _http(method: str, url: str, headers: dict, body: bytes | None) -> Any:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:400]
        raise ConnectorError(f"{exc.code} from {urllib.parse.urlparse(url).netloc}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise ConnectorError(f"could not reach {urllib.parse.urlparse(url).netloc}: {exc.reason}") from exc


def settled_until(until: str, settle_days: int, today: date | None = None) -> str:
    """Last day safe to plan on. Meta and Google keep revising the newest days (late
    conversions, invalid-click refunds) and returns take longer still, so days inside the settling window are skipped."""
    last = (today or date.today()) - timedelta(days=max(0, int(settle_days)))
    return min(date.fromisoformat(until), last).isoformat()


def merge_protected(old_rows: list[dict], new_rows: list[dict], counted_on: str | None = None) -> list[dict]:
    """Keep guardrail counts (uploaded by CSV) when a sync refreshes spend and outcomes.
    counted_on dates old counts that carry no date of their own, so they never look freshly counted."""
    keep = {(r["ad_id"], r["market"]): r for r in old_rows if r.get("guardrail_denominator") is not None}
    out = []
    for r in new_rows:
        old = keep.get((r["ad_id"], r["market"]))
        if old and r.get("guardrail_denominator") is None:
            # keep the old report date too, so the freshness check can see the counts are older than the outcomes
            r = {**r, "guardrail_numerator": old.get("guardrail_numerator"), "guardrail_denominator": old["guardrail_denominator"],
                 "guardrail_reported_on": old.get("guardrail_reported_on") or old.get("reported_on") or counted_on}
        out.append(r)
    return out


# -- secrets ------------------------------------------------------------------
def _fernet():
    key = os.environ.get("SPENDGUARD_SECRET_KEY")
    if not key:
        raise ConnectorError("Connectors need SPENDGUARD_SECRET_KEY (a Fernet key) on the API")
    from cryptography.fernet import Fernet
    return Fernet(key.encode())


def connectors_enabled() -> bool:
    return bool(os.environ.get("SPENDGUARD_SECRET_KEY"))


def seal(creds: dict) -> str:
    return _fernet().encrypt(json.dumps(creds).encode()).decode()


def unseal(token: str) -> dict:
    return json.loads(_fernet().decrypt(token.encode()))


# -- Meta Marketing API -------------------------------------------------------
def meta_rows(creds: dict, settings: dict, http: HttpFn = _http) -> list[dict]:
    """Ad-level insights broken down by region and platform.

    creds: access_token. settings: account_id (digits, without act_), outcome_action
    (an action_type such as offsite_conversion.fb_pixel_purchase), since, until.
    """
    acct = str(settings["account_id"]).removeprefix("act_")
    params = {
        "level": "ad", "fields": "ad_id,ad_name,spend,impressions,clicks,actions",
        "breakdowns": "region,publisher_platform", "limit": "500",
        "time_range": json.dumps({"since": settings["since"], "until": settings["until"]}),
        "access_token": creds["access_token"],
    }
    url = f"https://graph.facebook.com/{META_VERSION}/act_{acct}/insights?{urllib.parse.urlencode(params)}"
    action = settings.get("outcome_action") or "offsite_conversion.fb_pixel_purchase"
    rows, pages = [], 0
    while url and pages < 20:
        data = http("GET", url, {}, None) or {}
        for r in data.get("data", []):
            outcomes = sum(float(a.get("value", 0)) for a in r.get("actions", []) if a.get("action_type") == action)
            rows.append({
                "ad_id": f"meta_{r['ad_id']}", "ad_copy": r.get("ad_name", ""), "cta": "", "market": r.get("region") or "All regions",
                "country": "", "platform": (r.get("publisher_platform") or "facebook").title(), "audience": "", "channel": r.get("publisher_platform", ""),
                "os": "", "language": "", "spend_usd": float(r.get("spend") or 0), "outcomes": outcomes,
                "impressions": float(r.get("impressions") or 0), "clicks": float(r.get("clicks") or 0),
                "max_spend_usd": None, "guardrail_numerator": None, "guardrail_denominator": None,
                "delivery_date": settings["since"], "delivery_end_date": settings["until"],
        "reported_on": settings.get("read_on") or settings["until"],
            })
        url = (data.get("paging") or {}).get("next")
        pages += 1
    return rows


# -- Google Ads API -----------------------------------------------------------
def _b64(b: bytes) -> str:
    import base64
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _google_service_account_token(key: dict, http: HttpFn) -> str:
    """Service account JSON key -> access token (JWT bearer grant). The account must be added as a user
    on the Google Ads account. Always Google's own token endpoint, never the token_uri inside the key."""
    import time
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    iat = int(time.time())
    head = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = _b64(json.dumps({"iss": key["client_email"], "scope": "https://www.googleapis.com/auth/adwords",
                              "aud": GOOGLE_TOKEN_URL, "iat": iat, "exp": iat + 3600}).encode())
    try:
        priv = serialization.load_pem_private_key(key["private_key"].encode(), password=None)
        sig = priv.sign(f"{head}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())  # type: ignore[union-attr,call-arg]
    except (ValueError, TypeError, AttributeError, KeyError):
        raise ConnectorError("The private key in the service account JSON can't be read") from None
    body = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                   "assertion": f"{head}.{claims}.{_b64(sig)}"}).encode()
    tok = http("POST", GOOGLE_TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"}, body)
    if not tok or "access_token" not in tok:
        raise ConnectorError("Google did not return an access token for the service account")
    return tok["access_token"]


def _google_access_token(creds: dict, http: HttpFn) -> str:
    if creds.get("service_account_json"):
        try:
            key = json.loads(creds["service_account_json"])
        except (TypeError, ValueError):
            raise ConnectorError("The service account key is not valid JSON") from None
        return _google_service_account_token(key, http)
    body = urllib.parse.urlencode({
        "client_id": creds["client_id"], "client_secret": creds["client_secret"],
        "refresh_token": creds["refresh_token"], "grant_type": "refresh_token",
    }).encode()
    tok = http("POST", GOOGLE_TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"}, body)
    if not tok or "access_token" not in tok:
        raise ConnectorError("Google did not return an access token; check the OAuth client and refresh token")
    return tok["access_token"]


def google_ads_rows(creds: dict, settings: dict, http: HttpFn = _http) -> list[dict]:
    """Ad-level cost and conversions per campaign and network via googleAds:searchStream.

    creds: either service_account_json, or client_id + client_secret + refresh_token (OAuth); optional
    login_customer_id. Google retired developer tokens in September 2026 (the API ignores them), so one
    is sent only if given, for older API versions.
    settings: account_id (customer id, digits), since, until.
    """
    cid = str(settings["account_id"]).replace("-", "")
    token = _google_access_token(creds, http)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    if creds.get("developer_token"):
        headers["developer-token"] = creds["developer_token"]
    if creds.get("login_customer_id"):
        headers["login-customer-id"] = str(creds["login_customer_id"]).replace("-", "")
    query = (
        "SELECT ad_group_ad.ad.id, ad_group_ad.ad.name, campaign.name, segments.ad_network_type, "
        "metrics.cost_micros, metrics.impressions, metrics.clicks, metrics.conversions "
        f"FROM ad_group_ad WHERE segments.date BETWEEN '{settings['since']}' AND '{settings['until']}'"
    )
    url = f"https://googleads.googleapis.com/{GOOGLE_ADS_VERSION}/customers/{cid}/googleAds:searchStream"
    batches = http("POST", url, headers, json.dumps({"query": query}).encode()) or []
    agg: dict[tuple, dict] = defaultdict(lambda: {"spend": 0.0, "conv": 0.0, "imp": 0.0, "clk": 0.0, "name": ""})
    for batch in batches if isinstance(batches, list) else [batches]:
        for r in batch.get("results", []):
            ad = r.get("adGroupAd", {}).get("ad", {})
            key = (str(ad.get("id")), r.get("campaign", {}).get("name", "Campaign"), r.get("segments", {}).get("adNetworkType", "SEARCH"))
            m = r.get("metrics", {})
            a = agg[key]
            a["spend"] += int(m.get("costMicros", 0)) / 1e6
            a["conv"] += float(m.get("conversions", 0))
            a["imp"] += float(m.get("impressions", 0))
            a["clk"] += float(m.get("clicks", 0))
            a["name"] = ad.get("name") or a["name"]
    return [{
        "ad_id": f"gads_{ad_id}", "ad_copy": v["name"], "cta": "", "market": campaign, "country": "", "platform": "Google Ads",
        "audience": "", "channel": network.lower(), "os": "", "language": "", "spend_usd": round(v["spend"], 2),
        "outcomes": round(v["conv"]), "impressions": v["imp"], "clicks": v["clk"], "max_spend_usd": None,
        "guardrail_numerator": None, "guardrail_denominator": None, "delivery_date": settings["since"], "delivery_end_date": settings["until"],
        "reported_on": settings.get("read_on") or settings["until"],
    } for (ad_id, campaign, network), v in sorted(agg.items())]


# -- Simulated feed -------------------------------------------------------------
def simulated_rows(creds: dict, settings: dict, http: HttpFn = _http) -> list[dict]:
    """Made-up results for demoing connections without an ad account. They drift a little with the
    end date, so a later sync can move the plan and fire a plan-change alert."""
    end = date.fromisoformat(settings["until"])
    out = []
    for i, (ad, copy, market, platform, rate) in enumerate([
            ("sim_video", "Simulated video: the new trainer in motion", "California", "Instagram", .065),
            ("sim_video", "Simulated video: the new trainer in motion", "New York", "Instagram", .05),
            ("sim_carousel", "Simulated carousel: four colourways", "California", "Facebook", .045),
            ("sim_still", "Simulated still: product on white", "California", "Facebook", .03)]):
        wobble = 1 + ((end.toordinal() * (i + 3)) % 11 - 5) / 50
        clicks = int((900 - 120 * i) * wobble)
        spend = round(clicks * 0.9, 2)
        outcomes = int(clicks * rate)
        # a real account's guardrail counts (returns etc.) come from a CSV; the demo makes some up
        out.append({"ad_id": ad, "ad_copy": copy, "cta": "Shop Now", "market": market, "country": "US", "platform": platform,
                    "audience": "Simulated audience", "channel": platform.lower(), "os": "", "language": "en-US",
                    "spend_usd": spend, "outcomes": outcomes, "impressions": clicks * 38, "clicks": clicks,
                    "max_spend_usd": None, "guardrail_numerator": round(outcomes * (.03 + .015 * i)), "guardrail_denominator": outcomes,
                    "delivery_date": settings["since"], "delivery_end_date": settings["until"],
        "reported_on": settings.get("read_on") or settings["until"]})
    return out


FETCHERS = {"meta": meta_rows, "google_ads": google_ads_rows, "simulated": simulated_rows}
REQUIRED_CREDS = {"meta": ["access_token"], "google_ads": [], "simulated": []}


def missing_credentials(platform: str, creds: dict) -> list[str]:
    missing = [k for k in REQUIRED_CREDS[platform] if not creds.get(k)]
    if platform == "google_ads" and not creds.get("service_account_json"):
        missing += [k for k in ("client_id", "client_secret", "refresh_token") if not creds.get(k)]
        if missing:
            missing = ["service_account_json, or " + " + ".join(missing)]
    return missing
