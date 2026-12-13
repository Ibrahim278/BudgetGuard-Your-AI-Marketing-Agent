"""Matching ordinary ad exports to the upload format."""
import os
import tempfile

os.environ["SPENDGUARD_DEV_AUTH"] = "on"
os.environ.setdefault("SPENDGUARD_SQLITE", os.path.join(tempfile.mkdtemp(), "t.sqlite"))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.index import app  # noqa: E402
from server import columns as c  # noqa: E402
from server import uploads as up  # noqa: E402

client = TestClient(app)
META = """Reporting starts,Reporting ends,Ad name,Ad ID,Region,Results,Result indicator,Amount spent (USD),Impressions,Link clicks
,,,,,140,,2100,90000,2000
2026-11-02,2026-11-15,Holiday gift – video,1201,California,80,purchase,"1,200.50",50000,1200
2026-11-02,2026-11-15,Holiday gift – video,1202,California,60,purchase,899.50,40000,800
2026-11-02,2026-11-15,Trade in,1203,Texas,,purchase,100,1000,10
"""
GOOGLE = ("Ad performance\nNovember 2, 2026 - November 15, 2026\n"
          "Ad name\tAd ID\tRegion (Matched)\tCurrency code\tCost\tImpr.\tClicks\tConversions\n"
          "Spring\t9\tOhio\tUSD\t500.25\t10,000\t300\t41.50\nTotal: Account\t --\t --\tUSD\t500.25\t10,000\t300\t41.50\n")


def run(text, constants=None, **over):
    seen = c.inspect(text)
    return c.convert(text, {**seen["mapping"], **over}, {**seen["constants"], **(constants or {})}, seen["date_order"])


def test_meta_export():
    seen = c.inspect(META)
    assert seen["source"] == "meta" and seen["constants"] == {"platform": "Meta"} and seen["missing"] == []
    res = run(META)
    rows = up.parse_csv(res["csv"])
    assert [(r["ad_id"], r["outcomes"], r["spend_usd"]) for r in rows] == [("Holiday_gift_video", 80, 1200.5), ("Holiday_gift_video_2", 60, 899.5), ("Trade_in", 0, 100)]
    assert rows[0]["delivery_date"] == "2026-11-02" and rows[0]["delivery_end_date"] == "2026-11-15" and rows[0]["ad_copy"] == "Holiday gift – video"
    text = " ".join(res["notes"])
    assert "Skipped 1 row" in text and "read as 0" in text and "no return counts" in text


def test_google_export_with_title_lines_tabs_and_totals():
    seen = c.inspect(GOOGLE)
    assert seen["source"] == "google_ads" and seen["mapping"]["market"] == "Region (Matched)"
    res = run(GOOGLE)
    (row,) = up.parse_csv(res["csv"])
    assert (row["platform"], row["outcomes"], row["spend_usd"], row["impressions"]) == ("Google Ads", 41, 500.25, 10000)
    assert any("rounded down" in n for n in res["notes"]) and any("no delivery dates" in n for n in res["notes"])


def test_our_own_template_needs_no_matching():
    seen = c.inspect(up.TEMPLATE)
    assert seen["ready"] and seen["missing"] == []
    assert up.parse_csv(run(up.TEMPLATE)["csv"]) == up.parse_csv(up.TEMPLATE)


def test_asks_for_what_is_missing():
    text = "Creative name,Amount spent (EUR),Purchases\nA,10,2\n"
    assert c.inspect(text)["missing"] == ["market"]
    with pytest.raises(up.UploadError, match="market"):
        run(text)
    assert any("EUR" in n for n in run(text, {"market": "Germany"})["notes"])
    with pytest.raises(up.UploadError, match="only market and platform"):
        c.convert(text, {"ad_id": "Creative name", "outcomes": "Purchases"}, {"spend_usd": "5", "market": "x", "platform": "y"})


def test_dates_and_numbers():
    assert c.date_order(["05/06/2026"]) == "ambiguous" and c.date_order(["05/06/2026", "25/06/2026"]) == "dmy"
    assert c.date_order(["05/25/2026"]) == "mdy" and c.date_order(["2026-05-06"]) == ""
    assert c.iso_date("25/06/2026", "dmy", "d", 1) == "2026-06-25" == c.iso_date("Jun 25, 2026", "", "d", 1)
    assert c.number("1.234,56", "x", 1) == 1234.56 == c.number("$1,234.56", "x", 1) and c.number("--", "x", 1) is None
    for bad in ("abc", "nan", "inf", "-5"):
        with pytest.raises(up.UploadError):
            c.number(bad, "x", 1)


def test_returns_from_a_store_report():
    res = run(META)
    store = "UTM content,Shipping region,Orders,Returns\ntrade in,Texas,40,2\nUnknown ad,Texas,9,1\nHoliday gift – video,California,100,3\n"
    out = client.post("/api/py/uploads/returns", json={"csv": res["csv"], "returns_csv": store, "counted_on": "2026-12-05"}).json()
    rows = up.parse_csv(out["csv"])
    assert (rows[2]["guardrail_numerator"], rows[2]["guardrail_denominator"], rows[2]["guardrail_reported_on"]) == (2, 40, "2026-12-05")
    assert rows[0]["guardrail_numerator"] is None      # two ads share that name, so the total is not guessed at
    bad = client.post("/api/py/uploads/returns", json={"csv": res["csv"], "returns_csv": "a,b\n1,2\n", "counted_on": "2026-12-05"})
    assert bad.status_code == 422


def test_daily_rows_get_no_split_totals():
    ads = up.parse_csv("ad_id,market,platform,spend_usd,outcomes,delivery_date\na,TX,M,1,1,2026-11-01\na,TX,M,1,1,2026-11-02\n")
    with pytest.raises(up.UploadError, match="exactly one"):
        c.add_returns(ads, "ad,market,orders,returns\na,TX,10,1\n", "2026-12-01")


def test_routes_report_errors_plainly():
    assert client.post("/api/py/uploads/columns", json={"csv": "hello there"}).status_code == 422
    r = client.post("/api/py/uploads/convert", json={"csv": META, "mapping": {"ad_id": "Nope"}})
    assert r.status_code == 422 and "Nope" in r.json()["detail"]
