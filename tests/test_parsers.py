from pathlib import Path
import pytest
from rei.units import parse_price, parse_area_sqft
from rei.parsers import parse_gharghaderi_cards, parse_99aana_cards, split_location
from rei import db

FIX = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("text,expected", [
    ("रु. 7 Crore 85 Lakh", (78500000, "total")),
    ("रु. 29 Lakh 50 Thousand Per Aana", (2950000, "per_aana")),
    ("Rs.35,000,000", (35000000, "total")),
    ("Rs. 70000/ per month", (70000, "per_month")),
    ("रु. 3 Crore 10 Lakh 1", (31000000, "total")),   # stray typo digit ignored
    ("Negotiable", (None, None)),
])
def test_price(text, expected):
    assert parse_price(text) == expected


def test_area_units():
    assert parse_area_sqft("3 aana") == pytest.approx(1026.75)
    assert parse_area_sqft("0-4-1-3") == pytest.approx(4*342.25 + 85.5625 + 3*21.390625)
    assert parse_area_sqft("9.5anna") == pytest.approx(9.5*342.25)
    assert parse_area_sqft("1400 sq.ft") == 1400
    assert parse_area_sqft("5") is None                # bare number = road width


def test_location_split():
    assert split_location("Pasikot  Budhanilkantha, Kathmandu") == ("Pasikot", "Budhanilkantha", "Kathmandu")
    assert split_location("Matatirtha 8 Chandragiri, Kathmandu") == ("Matatirtha", "Chandragiri", "Kathmandu")


def test_gharghaderi_fixture():
    recs = parse_gharghaderi_cards((FIX / "gharghaderi_home.html").read_text(encoding="utf-8"))
    assert len(recs) == 24                              # 25 cards minus 1 plotting project
    land = next(r for r in recs if r["source_id"] == "9350")
    assert land["price_basis"] == "per_aana" and land["price_npr"] == pytest.approx(6_000_000)
    assert all(r["price_per_sqft"] is None for r in recs if r["listing_type"] == "rent")
    assert any(r["sold"] for r in recs)


def test_99aana_fixture_dedupes_and_uses_slug():
    recs = parse_99aana_cards((FIX / "99aana_home.html").read_text(encoding="utf-8"))
    assert len(recs) == 12                              # carousel renders cards twice
    assert len({r["source_id"] for r in recs}) == 12    # IDs repeat on-site, slugs don't
    assert next(r for r in recs if "lazimpat" in r["source_id"])["price_npr"] is None


def test_price_history_only_on_change(tmp_path):
    con = db.connect(str(tmp_path / "t.db"))
    rec = parse_gharghaderi_cards((FIX / "gharghaderi_home.html").read_text(encoding="utf-8"))[1]
    assert db.upsert_listing(con, rec) == "new"
    assert db.upsert_listing(con, rec) == "unchanged"
    rec2 = dict(rec, price_raw_value=rec["price_raw_value"] - 500_000, price_npr=rec["price_npr"] - 500_000)
    assert db.upsert_listing(con, rec2) == "price_changed"
    n = con.execute("SELECT COUNT(*) FROM price_history").fetchone()[0]
    assert n == 2
