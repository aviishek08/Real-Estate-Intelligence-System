"""Run: python tune_model.py [--source gharghaderi]

Compares a few settings of how strongly a thin neighborhood is pulled toward its municipality/district
average (ENC_SMOOTHING), using the same out-of-fold scoring as the real analysis.

Columns:
  r2_log          how much of the price-per-sq-ft variation the model explains (higher is better)
  median_err_%    typical size of the model's miss (lower is better)
  calib_slope     regress log(actual) on log(expected). 1.0 = well calibrated. Above 1 means the model
                  squeezes prices toward the middle: it under-predicts prime areas (false 'overpriced')
                  and over-predicts remote ones (false 'underpriced').
  top_exp10       median actual/expected among listings the model expects to be priciest (10%). Near 1.0 is good.
  bottom_exp10    the same for the cheapest-expected 10%.
  flagged_1.5sd_% / flagged_2sd_%   share of listings more than 1.5 / 2 typical errors from expectation.
"""
import argparse

import numpy as np
import pandas as pd

from rei import analysis as A
from rei import db

pd.set_option("display.width", 200)


def evaluate(df):
    out, metrics = A.model_valuation(A.flag_outliers(A._ensure_columns(df)))
    ok = out[~out["is_outlier"]]
    slope = float(np.polyfit(np.log(ok["expected_ppsf"]), ok["log_ppsf"], 1)[0])
    hi = ok.groupby("property_type")["expected_ppsf"].transform(lambda s: s >= s.quantile(.9))
    lo = ok.groupby("property_type")["expected_ppsf"].transform(lambda s: s <= s.quantile(.1))
    return {"r2_log": metrics["r2_log"], "median_err_%": metrics["median_abs_pct_error"],
            "calib_slope": round(slope, 2),
            "top_exp10": round(float(ok.loc[hi, "model_ratio"].median()), 2),
            "bottom_exp10": round(float(ok.loc[lo, "model_ratio"].median()), 2),
            "flagged_1.5sd_%": round(float((ok["model_z"].abs() > 1.5).mean() * 100), 1),
            "flagged_2sd_%": round(float((ok["model_z"].abs() > 2.0).mean() * 100), 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/listings.db")
    ap.add_argument("--source", default="gharghaderi")
    ap.add_argument("--values", type=float, nargs="+", default=[0.5, 1, 2, 3, 5])
    args = ap.parse_args()

    con = db.connect(args.db)
    df = A.load_sale_listings(con, source=args.source)
    con.close()
    print(f"{len(df)} listings. Trying ENC_SMOOTHING = {args.values} (current default: {A.ENC_SMOOTHING})\n")
    rows = {}
    for m in args.values:
        A.ENC_SMOOTHING = m
        rows[m] = evaluate(df)
        print(f"  done {m}")
    table = pd.DataFrame(rows).T
    table.index.name = "ENC_SMOOTHING"
    print("\n", table.to_string())
    best = table.assign(gap=(table["calib_slope"] - 1).abs() + table["median_err_%"] / 100).sort_values("gap").index[0]
    print(f"\nBest balance of low error and good calibration: ENC_SMOOTHING = {best}")
    print("To use it, change ENC_SMOOTHING near the top of rei/analysis.py and re-run run_analysis.py.")


if __name__ == "__main__":
    main()
