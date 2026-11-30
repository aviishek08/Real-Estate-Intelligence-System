"""Analysis: clean -> flag outliers -> location averages -> over/underpriced -> price changes.

Prices are compared per sq ft within the same property type, never raw price.
"""
import re

import numpy as np
import pandas as pd

MIN_GROUP = 8            # smallest group for an outlier test; smaller groups fall back to property type
MIN_ROWS_FOR_MODEL = 60
MIN_PLAUSIBLE_AREA_SQFT = 100   # nobody sells a 9.5 sq ft plot: such areas are parsing errors
OVER_RATIO, UNDER_RATIO = 1.25, 0.80      # fixed thresholds, used only by the neighborhood-median baseline
Z_FLAG = 2.0             # model verdict: beyond 2 typical errors (robust sigma of out-of-fold residuals)
EXTREME_RATIO = 3.0      # actual/expected beyond 3x either way is more likely a data error than a deal
ENC_SMOOTHING = 1.0      # how strongly a thin neighborhood is pulled toward its municipality/district average
                         # (1.0 won on tune_model.py: lowest error, calibration slope 1.01)

# Spelling variants that appear on the sites. Extend as you find more.
NEIGHBORHOOD_ALIASES = {
    "sakhu": "Sankhu", "sankhu": "Sankhu", "dukuchap": "Dukuchhap", "dukuchhap": "Dukuchhap",
    "kabhresthali": "Kavresthali", "kabhrestali": "Kavresthali", "karvesthali": "Kavresthali",
    "kavresthali": "Kavresthali", "kritipur": "Kirtipur", "kirtipur": "Kirtipur",
    "bhaisepati": "Bhaisepati", "baisepati": "Bhaisepati", "purano naikap": "Purano Naikap",
    "puranonaikap": "Purano Naikap", "kotheshwor": "Koteshwor", "koteshwor": "Koteshwor",
    "chunikhel": "Chunikhel", "chuni khel": "Chunikhel",
}
_NB_NOISE = re.compile(r"\b(kathmandu metropolis|metropolitan city|sub[- ]?metropolitan city|municipality|"
                       r"kathmandu|lalitpur|bhaktapur)\b", re.I)


_MUNI_NOISE = re.compile(r"\b(municipality|metropolis|metropolitan city|metropolitan|sub[- ]?metropolitan city|"
                         r"rural municipality|nagarpalika|city)\b", re.I)


def normalize_municipality(name):
    """'Kathmandu Metropolis' -> 'Kathmandu'; 'Chandragiri Municipality' -> 'Chandragiri'."""
    if not isinstance(name, str):
        return "Unknown"
    t = re.sub(r"\d+", " ", _MUNI_NOISE.sub(" ", name))
    t = re.sub(r"[^A-Za-z ]", " ", t)
    t = re.sub(r"\s+", " ", t).strip().title()
    return t or "Unknown"


KEYWORD_FEATURES = {      # words in the listing title that change what the price means
    "kw_commercial": r"commercial",
    "kw_highway": r"highway|main road|main-road|ring road|black ?top|\bchowk\b",
    "kw_planning": r"planning|plotting|plotted|\bplots?\b",
    "kw_building": r"\bhouse\b|\bbuilding\b|\bbungalow\b|\bvilla\b|\bcottage\b|\bbuilt\b",   # a building sits on the "land"
}


def add_title_features(df):
    title = df["title"].fillna("").str.lower() if "title" in df else pd.Series("", index=df.index)
    for col, pattern in KEYWORD_FEATURES.items():
        df[col] = title.str.contains(pattern, regex=True).astype(float)
    return df


def _ensure_columns(df):
    """Fill optional columns so the analysis also works on bare data frames (tests, other sources)."""
    df = df.copy()
    if "municipality" not in df:
        df["municipality"] = "Unknown"
    df["municipality"] = df["municipality"].map(normalize_municipality)
    for col in KEYWORD_FEATURES:
        if col not in df:
            df[col] = 0.0
    return df


def normalize_neighborhood(name):
    """'Lele Lalitpur' -> 'Lele'; 'PATHIBHARA HEIGHT COLONY' -> 'Pathibhara Height Colony';
    spelling variants merged via NEIGHBORHOOD_ALIASES. Nothing left -> 'Unknown'."""
    if not isinstance(name, str):
        return "Unknown"
    t = re.sub(r"\(.*?\)", " ", name)                 # drop '(Owner)'-style brackets
    t = _NB_NOISE.sub(" ", t)
    t = re.sub(r"\d+", " ", t)                         # ward numbers
    t = re.sub(r"[^A-Za-z ]", " ", t)
    t = re.sub(r"\s+", " ", t).strip().lower()
    if not t:
        return "Unknown"
    return NEIGHBORHOOD_ALIASES.get(t, t.title())


# ---------------------------------------------------------------- load
def load_sale_listings(con, source=None, active_only=True):
    """Sale listings with a usable price per sq ft. Rentals are excluded (monthly prices)."""
    q = """SELECT * FROM listings
           WHERE listing_type='sale' AND price_per_sqft IS NOT NULL AND area_sqft > 0
             AND property_type IN ('house','land','apartment')"""
    params = []
    if active_only:
        q += " AND is_active=1"
    if source:
        q += " AND source=?"
        params.append(source)
    df = pd.read_sql(q, con, params=params)
    small = df["area_sqft"] < MIN_PLAUSIBLE_AREA_SQFT          # e.g. '9.5' read as sq ft instead of aana
    df.attrs["excluded_small_area"] = int(small.sum())
    df = df[~small].reset_index(drop=True)
    df["neighborhood"] = df["neighborhood"].map(normalize_neighborhood)
    df["municipality"] = df["municipality"].map(normalize_municipality)
    df = drop_duplicate_listings(df)
    df.attrs["excluded_small_area"] = int(small.sum())
    df = add_title_features(df)
    df["district"] = df["district"].fillna("Unknown").str.strip().str.title()
    df["log_ppsf"] = np.log(df["price_per_sqft"])
    return df


def drop_duplicate_listings(df):
    """The same property is often posted twice (new listing ID, same price and plot). Keep the newest.
    Duplicates would count twice in averages and let the model 'see' a listing while scoring its twin."""
    df = df.copy()
    order = pd.to_numeric(df["source_id"], errors="coerce").fillna(-1)
    df = df.assign(_order=order).sort_values(["_order", "id"])
    key = ["property_type", "district", "neighborhood"]
    dup = df.assign(_a=df["area_sqft"].round(0), _p=(df["price_npr"] / 1000).round(0)) \
            .duplicated(subset=key + ["_a", "_p"], keep="last")
    out = df[~dup].drop(columns="_order").sort_index().reset_index(drop=True)
    out.attrs["duplicates_removed"] = int(dup.sum())
    return out


# ---------------------------------------------------------------- outliers
def _robust_z(x):
    med = np.median(x)
    mad = np.median(np.abs(x - med))
    if mad == 0:
        mad = np.std(x) or 1.0
    return 0.6745 * (x - med) / mad


def flag_outliers(df, threshold=3.5, nb_min=5, nb_mad_floor=0.10):
    """Flag likely data-entry errors with a robust z-score of log(price/sqft).

    Step 1: compare with the (property_type, district) group (whole property type if the group
            has fewer than MIN_GROUP listings).
    Step 2: if the listing's neighborhood has >= nb_min listings, it must ALSO be extreme within
            that neighborhood. This stops a whole cheap area (e.g. Sankhu) being mistaken for typos,
            which would hide it from the model. MAD floor keeps very uniform areas from over-flagging.
    """
    df = df.copy()
    df["outlier_z"] = np.nan
    for ptype, sub in df.groupby("property_type"):
        df.loc[sub.index, "outlier_z"] = _robust_z(sub["log_ppsf"].to_numpy())      # fallback
        for _, g in sub.groupby("district"):
            if len(g) >= MIN_GROUP:
                df.loc[g.index, "outlier_z"] = _robust_z(g["log_ppsf"].to_numpy())

    df["outlier_z_nb"] = np.nan
    for _, g in df.groupby(["property_type", "neighborhood"]):
        if len(g) >= nb_min and g["neighborhood"].iloc[0] != "Unknown":
            x = g["log_ppsf"].to_numpy()
            med = np.median(x)
            mad = max(np.median(np.abs(x - med)), nb_mad_floor)
            df.loc[g.index, "outlier_z_nb"] = 0.6745 * (x - med) / mad

    far_from_district = df["outlier_z"].abs() > threshold
    local_ok = df["outlier_z_nb"].isna() | (df["outlier_z_nb"].abs() > threshold)
    df["is_outlier"] = far_from_district & local_ok
    df["outlier_reason"] = np.where(
        df["is_outlier"],
        np.where(df["outlier_z"] > 0, "price far above similar listings (extra zero? wrong price basis or area?)",
                 "price far below similar listings (missing zero? per-aana price entered as total? wrong area?)"),
        "")
    return df


# ---------------------------------------------------------------- location stats
def location_stats(df, min_n=3):
    """Median/mean price per sq ft by property type and neighborhood (outliers excluded)."""
    clean = df[~df["is_outlier"]]
    g = clean.groupby(["property_type", "district", "neighborhood"])["price_per_sqft"]
    out = g.agg(n="count", median="median", mean="mean",
                p25=lambda s: s.quantile(.25), p75=lambda s: s.quantile(.75)).reset_index()
    out = out[out["n"] >= min_n].sort_values(["property_type", "median"], ascending=[True, False])
    return out.round(0)


def district_stats(df):
    clean = df[~df["is_outlier"]]
    return (clean.groupby(["property_type", "district"])["price_per_sqft"]
            .agg(n="count", median="median", mean="mean").reset_index().round(0)
            .sort_values(["property_type", "median"], ascending=[True, False]))


# ---------------------------------------------------------------- over/underpriced
def _label(ratio):
    return np.where(ratio > OVER_RATIO, "overpriced", np.where(ratio < UNDER_RATIO, "underpriced", "fair"))


def baseline_valuation(df):
    """Simple, explainable baseline: compare with the neighborhood median (district if too few)."""
    df = df.copy()
    clean = df[~df["is_outlier"]]
    nb = clean.groupby(["property_type", "district", "neighborhood"])["price_per_sqft"].agg(["median", "count"])
    di = clean.groupby(["property_type", "district"])["price_per_sqft"].median().rename("district_median")
    df = df.join(nb, on=["property_type", "district", "neighborhood"]).join(di, on=["property_type", "district"])
    df["baseline_ppsf"] = np.where(df["count"] >= 5, df["median"], df["district_median"])
    df["baseline_ratio"] = df["price_per_sqft"] / df["baseline_ppsf"]
    df["baseline_label"] = _label(df["baseline_ratio"])
    return df.drop(columns=["median", "count", "district_median"])


NUMERIC = ["area_sqft", "bedrooms", "bathrooms", "floors", "road_ft", "built_year_ce",
           "kw_commercial", "kw_highway", "kw_planning", "kw_building"]
CATEGORICAL = ["property_type", "district"]


def _encode(fit_df, apply_df, loo):
    """Price level of the place, as numbers. Three levels, each pulled toward the one above when thin:
         district  ->  municipality  ->  neighborhood      (all on log price per sq ft)
    So a neighborhood with one listing is judged mostly by its municipality, not by the whole district.
    loo=True (rows the encoder was fitted on): the row's own price is left out of its own encoding."""
    m = ENC_SMOOTHING
    overall = fit_df["log_ppsf"].mean()
    prior_t = fit_df.groupby(["property_type", "district"])["log_ppsf"].mean().to_dict()
    prior_p = fit_df.groupby("property_type")["log_ppsf"].mean().to_dict()
    prior_d = np.array([prior_t.get((p, d), prior_p.get(p, overall))
                        for p, d in zip(apply_df["property_type"], apply_df["district"])])
    y = apply_df["log_ppsf"].to_numpy()

    def level(col, prior):
        known = fit_df[fit_df[col] != "Unknown"]
        g = known.groupby(["property_type", col])["log_ppsf"].agg(["sum", "count"])
        sums, counts = g["sum"].to_dict(), g["count"].to_dict()
        keys = list(zip(apply_df["property_type"], apply_df[col]))
        s_ = np.array([sums.get(k, 0.0) for k in keys])
        c_ = np.array([counts.get(k, 0) for k in keys], dtype=float)
        if loo:
            member = (apply_df[col] != "Unknown").to_numpy().astype(float)
            s_, c_ = s_ - y * member, c_ - member
        return (s_ + m * prior) / (c_ + m), c_

    muni_enc, _ = level("municipality", prior_d)
    nb_enc, nb_count = level("neighborhood", muni_enc)
    return pd.DataFrame({"nb_enc": nb_enc, "muni_enc": muni_enc, "nb_count": nb_count}, index=apply_df.index)


def _make_pipeline(numeric, random_state):
    from sklearn.compose import ColumnTransformer
    from sklearn.ensemble import RandomForestRegressor
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder
    return Pipeline([
        ("prep", ColumnTransformer([
            ("cat", OneHotEncoder(handle_unknown="infrequent_if_exist", min_frequency=3), CATEGORICAL),
            ("num", SimpleImputer(strategy="median", add_indicator=True), numeric)])),
        ("rf", RandomForestRegressor(n_estimators=300, min_samples_leaf=2,
                                     random_state=random_state, n_jobs=-1)),
    ])


def model_valuation(df, random_state=42, z_flag=None):
    """Random forest on log(price/sqft), with the neighborhood's price level as a feature.
    Each listing is scored by a model that did NOT see it (5-fold out-of-fold; the neighborhood
    encoding is also rebuilt inside every fold), so the gap is an honest signal.
    Returns (df_with_predictions, metrics_dict)."""
    from sklearn.model_selection import KFold

    z_flag = Z_FLAG if z_flag is None else z_flag
    df = _ensure_columns(df)
    train = df[~df["is_outlier"]]
    if len(train) < MIN_ROWS_FOR_MODEL:
        for c in ("expected_ppsf", "model_ratio", "model_z"):
            df[c] = np.nan
        df["model_label"] = "n/a (too few rows)"
        return df, {"model": "skipped", "reason": f"need >= {MIN_ROWS_FOR_MODEL} clean rows, have {len(train)}"}

    for c in NUMERIC:
        if c not in df:
            df[c] = np.nan
    train = df.loc[train.index]
    numeric = [c for c in NUMERIC if train[c].notna().any()] + ["nb_enc", "muni_enc", "nb_count"]
    X_cols = CATEGORICAL + numeric
    y = train["log_ppsf"]

    oof = pd.Series(index=train.index, dtype=float)
    for tr_i, te_i in KFold(5, shuffle=True, random_state=random_state).split(train):
        tr, te = train.iloc[tr_i], train.iloc[te_i]
        Xtr = tr.join(_encode(tr, tr, loo=True))[X_cols]
        Xte = te.join(_encode(tr, te, loo=False))[X_cols]
        oof.iloc[te_i] = _make_pipeline(numeric, random_state).fit(Xtr, y.iloc[tr_i]).predict(Xte)

    final = _make_pipeline(numeric, random_state).fit(train.join(_encode(train, train, loo=True))[X_cols], y)
    rest = df.loc[df.index.difference(train.index)]
    df["expected_ppsf"] = np.nan
    df.loc[train.index, "expected_ppsf"] = np.exp(oof)                     # out-of-fold
    if len(rest):                                                          # outliers: scored by the full model
        df.loc[rest.index, "expected_ppsf"] = np.exp(final.predict(rest.join(_encode(train, rest, loo=False))[X_cols]))

    resid = (y - oof).to_numpy()
    sigma = float(1.4826 * np.median(np.abs(resid - np.median(resid)))) or 0.2   # robust spread of errors
    df["model_ratio"] = df["price_per_sqft"] / df["expected_ppsf"]
    df["model_z"] = np.log(df["model_ratio"]) / sigma
    df["model_label"] = np.where(df["model_z"] > z_flag, "overpriced",
                         np.where(df["model_z"] < -z_flag, "underpriced", "fair"))
    df["expected_price_npr"] = df["expected_ppsf"] * df["area_sqft"]

    ss_res, ss_tot = (resid ** 2).sum(), ((y - y.mean()) ** 2).sum()
    return df, {"model": "random_forest", "rows": int(len(train)),
                "r2_log": round(float(1 - ss_res / ss_tot), 3),
                "median_abs_pct_error": round(float(np.median(np.abs(np.exp(resid) - 1))) * 100, 1),
                "flag_if_gap_beyond_pct": (round((np.exp(z_flag * sigma) - 1) * 100),
                                           round((1 - np.exp(-z_flag * sigma)) * 100))}


def apply_verdict(df, z_flag=None):
    """Final call per listing. Cheap to recompute, so a dashboard slider can change z_flag instantly.
    Uses the model when it ran, otherwise the neighborhood-median baseline. Data errors and gaps beyond
    EXTREME_RATIO go to 'check data' instead of being called deals."""
    z_flag = Z_FLAG if z_flag is None else z_flag
    df = df.copy()
    use_model = "model_z" in df and df["model_z"].notna().any()
    if use_model:
        base = np.where(df["model_z"] > z_flag, "overpriced", np.where(df["model_z"] < -z_flag, "underpriced", "fair"))
        ratio = df["model_ratio"]
    else:
        base, ratio = df["baseline_label"], df["baseline_ratio"]
    extreme = (ratio > EXTREME_RATIO) | (ratio < 1 / EXTREME_RATIO)
    df["verdict"] = np.where(df["is_outlier"] | extreme, "check data", base)
    return df


def run_valuation(df, z_flag=None):
    df = flag_outliers(_ensure_columns(df))
    df = baseline_valuation(df)
    df, metrics = model_valuation(df, z_flag=z_flag)
    return apply_verdict(df, z_flag), metrics


# ---------------------------------------------------------------- price changes
def price_changes(con, min_days=1):
    """Listings whose price changed between scrapes. Needs price_history rows from >= 2 runs.
    Movements within min_days are ignored: a seller does not reprice twice in a day, so those are
    corrections of our own parsing, not market moves."""
    h = pd.read_sql("""SELECT h.listing_id, h.price_npr, h.seen_at, l.source, l.source_id, l.url,
                              l.property_type, l.neighborhood, l.district
                       FROM price_history h JOIN listings l ON l.id = h.listing_id
                       WHERE l.listing_type='sale' AND h.price_npr IS NOT NULL
                       ORDER BY h.listing_id, h.seen_at""", con)
    if h.empty:
        return pd.DataFrame()
    rows = []
    for lid, g in h.groupby("listing_id"):
        if len(g) < 2:
            continue
        first, last = g.iloc[0], g.iloc[-1]
        days = (pd.to_datetime(last["seen_at"]) - pd.to_datetime(first["seen_at"])).days
        if days < min_days or last["price_npr"] == first["price_npr"]:
            continue
        rows.append(dict(source=first["source"], source_id=first["source_id"], property_type=first["property_type"],
                         neighborhood=first["neighborhood"], district=first["district"],
                         first_price=first["price_npr"], last_price=last["price_npr"],
                         change_pct=round((last["price_npr"] / first["price_npr"] - 1) * 100, 1),
                         changes=len(g) - 1, days_tracked=days, url=first["url"]))
    return pd.DataFrame(rows).sort_values("change_pct") if rows else pd.DataFrame()
