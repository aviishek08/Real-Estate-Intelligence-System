import sqlite3
import pytest
from rei import db, analysis as A


def card(**kw):
    base = dict(source="gharghaderi", source_id="7346", url="u", title="Huge Land", listing_type="sale",
                property_type="land", price_text="13 Lakh Per Aana", price_raw_value=1_300_000.0,
                price_basis="per_aana", area_text="9.5", bedrooms=None, bathrooms=None, road_ft=None,
                location_raw="", neighborhood="Tathali", municipality=None, district="Bhaktapur",
                featured=0, sold=0, area_sqft=9.5, price_npr=1_300_000 * 9.5 / 342.25, price_per_sqft=3798.39)
    base.update(kw)
    return base


def test_area_correction_is_not_a_price_change(tmp_path):
    con = db.connect(str(tmp_path / "h.db"))
    db.upsert_listing(con, card())
    assert con.execute("SELECT COUNT(*) FROM price_history").fetchone()[0] == 1
    db.update_detail(con, "gharghaderi", "7346", dict(detail_area_sqft=9.5 * 342.25, area_unit_assumed=True))
    rows = con.execute("SELECT price_npr, price_raw_value FROM price_history").fetchall()
    assert len(rows) == 1                                           # no fake "change" row
    assert rows[0]["price_npr"] == pytest.approx(1_300_000 * 9.5)   # old row recomputed to ~Rs 1.2 crore
    assert rows[0]["price_raw_value"] == 1_300_000.0
    assert A.price_changes(con).empty
    con.close()


def test_real_seller_change_is_reported_and_same_day_noise_is_not(tmp_path):
    con = db.connect(str(tmp_path / "h2.db"))
    db.upsert_listing(con, card(area_sqft=3251.375, price_npr=12_350_000.0, price_per_sqft=3798.39))
    new_raw = 1_100_000.0                                           # seller drops the per-aana rate
    db.upsert_listing(con, card(price_raw_value=new_raw, area_sqft=3251.375,
                                price_npr=new_raw * 3251.375 / 342.25, price_per_sqft=new_raw / 342.25))
    assert A.price_changes(con).empty                               # same day: ignored
    con.execute("UPDATE price_history SET seen_at='2026-11-20T08:00:00+00:00' WHERE id=(SELECT MIN(id) FROM price_history)")
    con.commit()
    ch = A.price_changes(con)
    assert len(ch) == 1
    assert ch.iloc[0]["change_pct"] == pytest.approx(-15.4, abs=0.1)         # 13 lakh -> 11 lakh per aana
    assert ch.iloc[0]["days_tracked"] >= 3
    con.close()


def test_old_database_gets_the_new_column(tmp_path):
    path = str(tmp_path / "old.db")
    old = sqlite3.connect(path)
    old.executescript("""CREATE TABLE listings (id INTEGER PRIMARY KEY, source TEXT, source_id TEXT);
        CREATE TABLE price_history (id INTEGER PRIMARY KEY AUTOINCREMENT, listing_id INTEGER,
            price_npr REAL, price_per_sqft REAL, price_basis TEXT, seen_at TEXT NOT NULL);""")
    old.commit()
    old.close()
    con = db.connect(path)
    cols = {r[1] for r in con.execute("PRAGMA table_info(price_history)")}
    assert "price_raw_value" in cols
    con.close()
