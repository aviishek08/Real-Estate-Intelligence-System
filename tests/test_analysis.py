import numpy as np
import pandas as pd
from rei import analysis as A


def make_df(n=240, seed=0):
    rng = np.random.default_rng(seed)
    base = {"Gothatar": 22000, "Mulpani": 20000, "Imadol": 25000, "Bhangal": 27000,
            "Tokha": 18000, "Sinamangal": 30000}
    rows = []
    for i in range(n):
        nb = list(base)[i % len(base)]
        ptype = "house" if i % 3 else "land"
        area = float(rng.choice([1026.75, 1197.875, 1369, 1711.25, 2053.5]))
        ppsf = base[nb] * (0.9 if ptype == "land" else 1.0) * np.exp(rng.normal(0, 0.15))
        rows.append(dict(source="t", source_id=str(i), property_type=ptype, district="Kathmandu",
                         neighborhood=nb, area_sqft=area, price_per_sqft=ppsf,
                         bedrooms=float(rng.integers(2, 7)) if ptype == "house" else np.nan,
                         bathrooms=np.nan, floors=np.nan, road_ft=float(rng.choice([8, 13, 20])),
                         built_year_ce=np.nan))
    df = pd.DataFrame(rows)
    df["log_ppsf"] = np.log(df["price_per_sqft"])
    return df


def test_typo_is_flagged_as_outlier_and_excluded_from_averages():
    df = make_df()
    df.loc[3, "price_per_sqft"] *= 10                       # the "extra zero" typo
    df["log_ppsf"] = np.log(df["price_per_sqft"])
    out = A.flag_outliers(df)
    assert out.loc[3, "is_outlier"]
    assert out["is_outlier"].sum() <= 4                      # not flagging half the data
    stats = A.location_stats(out)
    assert stats["median"].max() < 60000                     # the 10x row did not leak into medians


def test_model_marks_cheap_and_expensive_listings():
    df = make_df()
    cheap, dear = 10, 11
    df.loc[cheap, "price_per_sqft"] *= 0.55
    df.loc[dear, "price_per_sqft"] *= 1.5
    df["log_ppsf"] = np.log(df["price_per_sqft"])
    out, metrics = A.run_valuation(df)
    assert metrics["model"] == "random_forest" and metrics["r2_log"] > 0.3
    assert out.loc[cheap, "verdict"] == "underpriced"
    assert out.loc[dear, "verdict"] == "overpriced"
    assert (out["verdict"] == "fair").mean() > 0.6           # most listings are ordinary


def test_too_few_rows_falls_back_to_baseline():
    df = make_df(n=30)
    out, metrics = A.run_valuation(df)
    assert metrics["model"] == "skipped"
    assert set(out["verdict"]) <= {"fair", "overpriced", "underpriced", "check data"}


def test_normalize_neighborhood():
    n = A.normalize_neighborhood
    assert n("Lele Lalitpur") == "Lele"
    assert n("Sakhu") == n("Sankhu") == "Sankhu"
    assert n("PATHIBHARA HEIGHT COLONY") == "Pathibhara Height Colony"
    assert n("Lalitpur") == "Unknown" and n(None) == "Unknown"


def test_extreme_gap_is_sent_to_data_check_not_called_a_deal():
    df = make_df()
    df.loc[5, "price_per_sqft"] *= 4.0 / 1.0 * 0.9           # ~3.6x the neighborhood level
    df["log_ppsf"] = np.log(df["price_per_sqft"])
    out, _ = A.run_valuation(df)
    assert out.loc[5, "verdict"] == "check data"


def test_thin_cheap_neighborhood_is_not_blindly_called_underpriced():
    """A remote area with only a few listings, all cheap: the model must learn it is cheap there."""
    df = make_df(n=240)
    rng = np.random.default_rng(1)
    extra = []
    for i in range(5):
        extra.append(dict(source="t", source_id=f"s{i}", property_type="land", district="Kathmandu",
                          neighborhood="Sankhu", area_sqft=2053.5,
                          price_per_sqft=3000 * np.exp(rng.normal(0, 0.1)), bedrooms=np.nan,
                          bathrooms=np.nan, floors=np.nan, road_ft=13.0, built_year_ce=np.nan))
    df = pd.concat([df, pd.DataFrame(extra)], ignore_index=True)
    df["log_ppsf"] = np.log(df["price_per_sqft"])
    out, _ = A.run_valuation(df)
    sank = out[out["neighborhood"] == "Sankhu"]
    assert (sank["verdict"] == "underpriced").sum() <= 1
    assert sank["expected_ppsf"].median() < 8000              # nowhere near the Rs 20,000 city level


def test_normalize_municipality():
    n = A.normalize_municipality
    assert n("Kathmandu Metropolis") == "Kathmandu"
    assert n("Chandragiri Municipality") == "Chandragiri"
    assert n(None) == "Unknown" and n("") == "Unknown"


def test_title_keywords_become_features():
    df = pd.DataFrame({"title": ["8 Aana Commercial Land on Main Highway", "Land in Imadol", None,
                                 "Planning land, 4 plots"]})
    out = A.add_title_features(df)
    assert out["kw_commercial"].tolist() == [1.0, 0.0, 0.0, 0.0]
    assert out["kw_highway"].tolist() == [1.0, 0.0, 0.0, 0.0]
    assert out["kw_planning"].tolist() == [0.0, 0.0, 0.0, 1.0]


def test_thin_neighborhood_inherits_its_municipality_level():
    """One listing in a brand-new neighborhood of a cheap municipality: expectation follows the municipality."""
    df = make_df(n=240)
    df["municipality"] = "Kathmandu"
    rng = np.random.default_rng(2)
    extra = []
    for i in range(40):                                   # cheap municipality: 8 neighborhoods x 5 plots
        extra.append(dict(source="t", source_id=f"c{i}", property_type="land", district="Kathmandu",
                          municipality="Chandragiri", neighborhood=f"Hill{i % 8}", area_sqft=1711.25,
                          price_per_sqft=3500 * np.exp(rng.normal(0, 0.12)), bedrooms=np.nan, bathrooms=np.nan,
                          floors=np.nan, road_ft=13.0, built_year_ce=np.nan))
    extra.append(dict(source="t", source_id="new", property_type="land", district="Kathmandu",
                      municipality="Chandragiri", neighborhood="Dahachowk", area_sqft=1711.25,
                      price_per_sqft=3500.0, bedrooms=np.nan, bathrooms=np.nan, floors=np.nan,
                      road_ft=13.0, built_year_ce=np.nan))
    df = pd.concat([df, pd.DataFrame(extra)], ignore_index=True)
    df["log_ppsf"] = np.log(df["price_per_sqft"])
    out, _ = A.run_valuation(df)
    row = out[out["source_id"] == "new"].iloc[0]
    assert row["expected_ppsf"] < 9000                    # not the Rs 20,000 district level
    assert row["verdict"] != "underpriced"


def test_loader_drops_implausibly_small_areas(tmp_path):
    from rei import db
    con = db.connect(str(tmp_path / "t.db"))
    base = dict(source="gharghaderi", url="u", title="t", listing_type="sale", property_type="land",
                price_text="x", price_basis="total", area_text="a", bedrooms=None, bathrooms=None, road_ft=None,
                location_raw="", neighborhood="Imadol", municipality=None, district="Lalitpur", featured=0, sold=0)
    db.upsert_listing(con, dict(base, source_id="ok", price_raw_value=2e7, price_npr=2e7, area_sqft=1369.0,
                                price_per_sqft=2e7 / 1369))
    db.upsert_listing(con, dict(base, source_id="bad", price_raw_value=36084.0, price_npr=36084.0, area_sqft=9.5,
                                price_per_sqft=36084.0 / 9.5))
    con.commit()
    df = A.load_sale_listings(con)
    assert df["source_id"].tolist() == ["ok"] and df.attrs["excluded_small_area"] == 1


def test_building_keyword_and_duplicates(tmp_path):
    from rei import db
    out = A.add_title_features(pd.DataFrame({"title": ["Beautiful House built on 3 aana", "Land in Imadol"]}))
    assert out["kw_building"].tolist() == [1.0, 0.0]

    con = db.connect(str(tmp_path / "d.db"))
    base = dict(source="gharghaderi", url="u", title="t", listing_type="sale", property_type="land",
                price_text="x", price_basis="total", area_text="a", bedrooms=None, bathrooms=None, road_ft=None,
                location_raw="", neighborhood="Kamaladi", municipality=None, district="Kathmandu", featured=0, sold=0,
                price_raw_value=312e6, price_npr=312e6, area_sqft=4107.0, price_per_sqft=312e6 / 4107)
    db.upsert_listing(con, dict(base, source_id="9582"))
    db.upsert_listing(con, dict(base, source_id="9583"))                          # same property posted again
    db.upsert_listing(con, dict(base, source_id="9999", neighborhood="Imadol"))   # different place: kept
    con.commit()
    df = A.load_sale_listings(con)
    assert sorted(df["source_id"]) == ["9583", "9999"]                            # newest copy kept
    assert df.attrs["duplicates_removed"] == 1
    con.close()
