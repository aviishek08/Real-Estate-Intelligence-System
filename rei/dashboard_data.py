"""Data preparation for the dashboard. All logic lives here (and is tested); dashboard/app.py only draws."""
import numpy as np
import pandas as pd

from . import analysis as A
from . import db

LISTING_COLS = ["source_id", "property_type", "neighborhood", "municipality", "district", "area_sqft",
                "price_npr", "price_per_sqft", "expected_ppsf", "gap_pct", "verdict", "url"]


def load(db_path, source):
    """Read the database and run the full valuation once.
    Returns (df, metrics, notes, price_changes). df is empty if there is nothing to analyse."""
    con = db.connect(db_path)
    try:
        raw = A.load_sale_listings(con, source=source)
        notes = {"duplicates_removed": raw.attrs.get("duplicates_removed", 0),
                 "excluded_small_area": raw.attrs.get("excluded_small_area", 0)}
        changes = A.price_changes(con)
        if source:
            changes = changes[changes["source"] == source] if len(changes) else changes
    finally:
        con.close()
    if len(raw) < 20:
        return pd.DataFrame(), {}, notes, changes
    df, metrics = A.run_valuation(raw)
    expected = df["expected_ppsf"].fillna(df["baseline_ppsf"])        # baseline if the model did not run
    df["expected_ppsf"] = expected
    df["gap_pct"] = (df["price_per_sqft"] / expected - 1) * 100
    return df, metrics, notes, changes


def relabel(df, z_flag):
    """Re-apply the verdict with a different sensitivity (instant: no model refit)."""
    return A.apply_verdict(df, z_flag)


def kpis(df):
    v = df["verdict"].value_counts()
    return {"listings": int(len(df)),
            "median_ppsf": float(df["price_per_sqft"].median()),
            "fair": int(v.get("fair", 0)), "overpriced": int(v.get("overpriced", 0)),
            "underpriced": int(v.get("underpriced", 0)), "check_data": int(v.get("check data", 0))}


def area_prices(df, level="district", property_type=None, min_n=5):
    """Median / quartiles of price per sq ft by place. Suspected data errors are excluded."""
    clean = df[~df["is_outlier"]]
    if property_type:
        clean = clean[clean["property_type"] == property_type]
    g = clean.groupby(["property_type", level])["price_per_sqft"]
    out = g.agg(n="count", median="median", mean="mean",
                p25=lambda s: s.quantile(.25), p75=lambda s: s.quantile(.75)).reset_index()
    out = out[(out["n"] >= min_n) & (out[level] != "Unknown")]
    return out.sort_values("median", ascending=False).round(0).reset_index(drop=True)


def listing_table(df, verdicts=None, property_types=None, districts=None, sort_by="gap_pct",
                  ascending=True, limit=200):
    """Listings for the over/underpriced tab, with a readable gap column (+40 = 40% above expectation)."""
    t = df
    if verdicts:
        t = t[t["verdict"].isin(verdicts)]
    if property_types:
        t = t[t["property_type"].isin(property_types)]
    if districts:
        t = t[t["district"].isin(districts)]
    t = t.sort_values(sort_by, ascending=ascending).head(limit)
    cols = [c for c in LISTING_COLS if c in t.columns]
    out = t[cols].copy()
    for c, nd in (("area_sqft", 0), ("price_npr", 0), ("price_per_sqft", 0), ("expected_ppsf", 0), ("gap_pct", 0)):
        if c in out:
            out[c] = out[c].round(nd)
    return out.reset_index(drop=True)


def data_quality_table(df):
    """Listings the analysis refuses to judge, with the reason in plain words."""
    t = df[df["verdict"] == "check data"].copy()
    ratio = t["price_per_sqft"] / t["expected_ppsf"]
    t["reason"] = np.where(t["is_outlier"], t["outlier_reason"],
                           np.where(ratio > 1, "more than 3x what similar listings suggest",
                                    "less than a third of what similar listings suggest"))
    cols = [c for c in ["source_id", "property_type", "neighborhood", "price_text", "area_text",
                        "price_per_sqft", "reason", "url"] if c in t.columns]
    return t.sort_values("price_per_sqft", ascending=False)[cols].round(0).reset_index(drop=True)


def price_distribution(df, property_type=None):
    clean = df[~df["is_outlier"]]
    if property_type:
        clean = clean[clean["property_type"] == property_type]
    return clean[["property_type", "price_per_sqft", "area_sqft", "verdict"]].copy()


def changes_table(changes):
    if changes is None or len(changes) == 0:
        return pd.DataFrame()
    cols = ["property_type", "neighborhood", "district", "first_price", "last_price", "change_pct",
            "days_tracked", "url"]
    return changes[[c for c in cols if c in changes.columns]].round(1).reset_index(drop=True)
