"""Run: python run_analysis.py [--source gharghaderi] [--db data/listings.db]

Prints a summary and writes CSV files to data/analysis/.
"""
import argparse
import os

import pandas as pd

from rei import db, analysis as A

pd.set_option("display.width", 220)
pd.set_option("display.max_columns", 30)
pd.set_option("display.max_colwidth", 40)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/listings.db")
    ap.add_argument("--source", default=None, help="gharghaderi or 99aana (default: both, mixed)")
    ap.add_argument("--out", default="data/analysis")
    ap.add_argument("--z-flag", type=float, default=A.Z_FLAG,
                    help="how many typical errors away a price must be to be called over/underpriced (default %(default)s; lower = more flags)")
    args = ap.parse_args()

    con = db.connect(args.db)
    df = A.load_sale_listings(con, source=args.source)
    print(f"{len(df)} sale listings with a usable price per sq ft"
          + (f" (source: {args.source})" if args.source else ""))
    if df.attrs.get("duplicates_removed"):
        print(f"({df.attrs['duplicates_removed']} duplicate postings of the same property removed)")
    if df.attrs.get("excluded_small_area"):
        print(f"({df.attrs['excluded_small_area']} listings left out: area under {A.MIN_PLAUSIBLE_AREA_SQFT} sq ft "
              f"is almost certainly a parsing error. Run inspect_listing.py <id> to look at one.)")
    if len(df) < 20:
        print("Too few listings for a meaningful analysis. Scrape more first.")
        return

    df, metrics = A.run_valuation(df, z_flag=args.z_flag)
    os.makedirs(args.out, exist_ok=True)
    print("\nModel:", metrics)
    print("\nVerdicts:\n", df["verdict"].value_counts().to_string())

    cols = ["source_id", "property_type", "neighborhood", "area_sqft", "price_npr", "price_per_sqft",
            "expected_ppsf", "model_ratio", "verdict", "url"]
    show = [c for c in cols if c in df.columns]
    print("\nMost UNDERPRICED vs expectation:")
    print(df[df["verdict"] == "underpriced"].sort_values("model_ratio").head(8)[show].round(2).to_string(index=False))
    print("\nMost OVERPRICED vs expectation:")
    print(df[df["verdict"] == "overpriced"].sort_values("model_ratio", ascending=False).head(8)[show].round(2).to_string(index=False))
    print("\nNeeds a data check (likely typos):")
    print(df[df["is_outlier"]][["source_id", "property_type", "neighborhood", "price_text", "area_text",
                                "price_per_sqft", "outlier_reason"]].head(12).round(0).to_string(index=False))

    loc = A.location_stats(df)
    print("\nPrice per sq ft by district:\n", A.district_stats(df).to_string(index=False))
    print("\nTop neighborhoods with at least 5 listings (median Rs/sq ft):\n",
          loc[loc["n"] >= 5].groupby("property_type").head(5).to_string(index=False))

    df.to_csv(f"{args.out}/valuations.csv", index=False)
    loc.to_csv(f"{args.out}/location_stats.csv", index=False)
    changes = A.price_changes(con)
    if len(changes):
        changes.to_csv(f"{args.out}/price_changes.csv", index=False)
        print("\nPrice changes tracked:\n", changes.head(10).to_string(index=False))
    else:
        print("\nNo price changes yet. Run the scraper again on another day to start tracking.")
    print(f"\nCSV files written to {args.out}/")
    con.close()


if __name__ == "__main__":
    main()
