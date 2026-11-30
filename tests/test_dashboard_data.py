import numpy as np
import pytest
from rei import db, dashboard_data as D
from tests.test_analysis import make_df


def build_db(path, n=240):
    con = db.connect(path)
    df = make_df(n)
    for _, r in df.iterrows():
        db.upsert_listing(con, dict(
            source="gharghaderi", source_id=r.source_id, url=f"https://x/{r.source_id}", title=f"{r.property_type} at {r.neighborhood}",
            listing_type="sale", property_type=r.property_type, price_text="x", price_raw_value=r.price_per_sqft * r.area_sqft,
            price_basis="total", price_npr=r.price_per_sqft * r.area_sqft, area_text="a", area_sqft=r.area_sqft,
            price_per_sqft=r.price_per_sqft, bedrooms=None if r.bedrooms != r.bedrooms else r.bedrooms, bathrooms=None,
            road_ft=r.road_ft, location_raw="", neighborhood=r.neighborhood, municipality=None, district="Kathmandu",
            featured=0, sold=0))
    # one planted typo
    con.execute("UPDATE listings SET price_npr=price_npr*10, price_per_sqft=price_per_sqft*10 WHERE source_id='7'")
    con.commit()
    con.close()


@pytest.fixture
def data(tmp_path):
    path = str(tmp_path / "d.db")
    build_db(path)
    return D.load(path, "gharghaderi")


def test_load_and_kpis_add_up(data):
    df, metrics, notes, changes = data
    k = D.kpis(df)
    assert k["listings"] == len(df)
    assert k["fair"] + k["overpriced"] + k["underpriced"] + k["check_data"] == k["listings"]
    assert metrics["model"] == "random_forest" and notes["duplicates_removed"] >= 0
    assert (df.loc[df["source_id"] == "7", "verdict"] == "check data").all()          # the planted typo


def test_gap_pct_matches_expected_price(data):
    df = data[0]
    r = df.iloc[0]
    assert r["gap_pct"] == pytest.approx((r["price_per_sqft"] / r["expected_ppsf"] - 1) * 100)


def test_sensitivity_slider_changes_flag_count_without_refit(data):
    df = data[0]
    strict = D.kpis(D.relabel(df, 3.0))
    loose = D.kpis(D.relabel(df, 1.0))
    assert loose["overpriced"] + loose["underpriced"] > strict["overpriced"] + strict["underpriced"]
    assert loose["check_data"] == strict["check_data"]                                 # data errors do not depend on it


def test_area_prices_respects_min_n_and_excludes_outliers(data):
    df = data[0]
    t = D.area_prices(df, "neighborhood", "house", min_n=10)
    assert (t["n"] >= 10).all() and set(t["property_type"]) == {"house"}
    assert t["median"].max() < 60000                                                    # the 10x typo is not in the medians


def test_listing_table_filters_and_sorts(data):
    df = data[0]
    t = D.listing_table(df, verdicts=["underpriced"], property_types=["land"], sort_by="gap_pct")
    assert set(t["verdict"]) <= {"underpriced"} and set(t["property_type"]) <= {"land"}
    assert t["gap_pct"].is_monotonic_increasing and (t["gap_pct"] < 0).all()


def test_data_quality_table_explains_reasons(data):
    q = D.data_quality_table(data[0])
    assert len(q) >= 1 and q["reason"].str.len().min() > 10
    assert "7" in q["source_id"].tolist()


def test_too_few_listings_returns_empty(tmp_path):
    path = str(tmp_path / "e.db")
    db.connect(path).close()
    df, metrics, notes, changes = D.load(path, "gharghaderi")
    assert df.empty and metrics == {}
