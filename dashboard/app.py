"""Real Estate Price Intelligence: Nepal. Run from the project root:  streamlit run dashboard/app.py"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))                      # so `import rei` works when launched from anywhere

import altair as alt
import streamlit as st

from rei import analysis as A
from rei import dashboard_data as D

DB_PATH = os.environ.get("REI_DB", str(ROOT / "data" / "listings.db"))
SOURCES = {"gharghaderi": "Gharghaderi (live listings)",
           "99aana": "99aana (historical snapshot, 2023 to early 2024)"}

st.set_page_config(page_title="Nepal Real Estate Price Intelligence", page_icon="🏠", layout="wide")


@st.cache_data(show_spinner="Analysing listings (about 10 seconds the first time)...", ttl=3600)
def get_data(source):
    return D.load(DB_PATH, source)


def rs(x):
    """Rs 12,345,678 -> 'Rs 1.23 crore' style, the way Nepali listings quote prices."""
    if x >= 1e7:
        return f"Rs {x / 1e7:.2f} crore"
    if x >= 1e5:
        return f"Rs {x / 1e5:.1f} lakh"
    return f"Rs {x:,.0f}"


LINK = st.column_config.LinkColumn("Listing", display_text="open")

# sidebar
st.sidebar.title("Filters")
source = st.sidebar.radio("Data source", list(SOURCES), format_func=SOURCES.get)
sensitivity = st.sidebar.slider(
    "Flag sensitivity", min_value=1.0, max_value=3.0, value=float(A.Z_FLAG), step=0.25,
    help="How many typical model errors away from the expected price a listing must be to be called "
         "over- or underpriced. Lower = more listings flagged.")

if not Path(DB_PATH).exists():
    st.error(f"Database not found at {DB_PATH}. Run `python run_scrape.py` first.")
    st.stop()

df, metrics, notes, changes = get_data(source)
st.title("🏠 Nepal Real Estate Price Intelligence")
if df.empty:
    st.warning("Not enough listings with a usable price and area for this source yet. Scrape more first.")
    st.stop()

df = D.relabel(df, sensitivity)
ptype = st.sidebar.selectbox("Property type", ["All"] + sorted(df["property_type"].unique()))
districts = st.sidebar.multiselect("District", sorted(df["district"].unique()))
view = df
if ptype != "All":
    view = view[view["property_type"] == ptype]
if districts:
    view = view[view["district"].isin(districts)]

st.caption(f"Source: {SOURCES[source]}. Data last refreshed: {str(df['last_seen'].max())[:16].replace('T', ' ')} UTC. "
           f"Only sale listings with a price and a land/floor area are analysed; prices are compared per sq ft.")

#headline numbers
k = D.kpis(view)
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Listings analysed", f"{k['listings']:,}")
c2.metric("Median price / sq ft", f"Rs {k['median_ppsf']:,.0f}")
c3.metric("Overpriced", f"{k['overpriced']:,}")
c4.metric("Underpriced", f"{k['underpriced']:,}")
c5.metric("Need a data check", f"{k['check_data']:,}")

tab_prices, tab_deals, tab_quality, tab_changes, tab_method = st.tabs(
    ["Prices by area", "Over & underpriced", "Data quality", "Price changes", "How it works"])

#  prices by area
with tab_prices:
    level = st.radio("Group by", ["district", "neighborhood"], horizontal=True)
    min_n = st.slider("Minimum listings per place", 3, 30, 5 if level == "neighborhood" else 10)
    table = D.area_prices(view, level, None if ptype == "All" else ptype, min_n)
    if table.empty:
        st.info("No place has that many listings with the current filters. Lower the minimum.")
    else:
        top = table.head(25)
        chart = (alt.Chart(top).mark_bar()
                 .encode(x=alt.X("median:Q", title="Median price per sq ft (Rs)"),
                         y=alt.Y(f"{level}:N", sort="-x", title=None),
                         color=alt.Color("property_type:N", title="Type"),
                         tooltip=[level, "property_type", "n", "median", "p25", "p75"])
                 .properties(height=max(200, 24 * len(top))))
        st.altair_chart(chart)
        st.caption("Medians exclude listings flagged as likely data errors. 'p25' and 'p75' are the "
                   "middle half of prices in that place.")
        st.dataframe(table, hide_index=True)

    st.subheader("How prices are spread")
    dist = D.price_distribution(view, None if ptype == "All" else ptype)
    hist = (alt.Chart(dist).mark_bar()
            .encode(x=alt.X("price_per_sqft:Q", bin=alt.Bin(maxbins=40), title="Price per sq ft (Rs)"),
                    y=alt.Y("count()", title="Listings"), color=alt.Color("property_type:N", title="Type"))
            .properties(height=260))
    st.altair_chart(hist)

#  over & underpriced
with tab_deals:
    st.markdown("A listing is **underpriced** or **overpriced** when its price per sq ft is far from what the model "
                "expects for that type, place, size and features. This is a lead to check by hand, not a verdict: "
                "road access, land quality and legal status are not in the listings.")
    which = st.radio("Show", ["Underpriced", "Overpriced"], horizontal=True)
    t = D.listing_table(view, verdicts=[which.lower()], sort_by="gap_pct", ascending=(which == "Underpriced"), limit=100)
    if t.empty:
        st.info("Nothing flagged with the current filters and sensitivity.")
    else:
        st.dataframe(t.rename(columns={"gap_pct": "gap_vs_expected_%"}), hide_index=True,
                     column_config={"url": LINK})
        st.caption("gap_vs_expected_%: -40 means 40% cheaper per sq ft than the model expects; +40 means 40% dearer.")

    st.subheader("Size vs price")
    scatter = (alt.Chart(view).mark_circle(size=40, opacity=0.6)
               .encode(x=alt.X("area_sqft:Q", scale=alt.Scale(type="log"), title="Area (sq ft, log scale)"),
                       y=alt.Y("price_per_sqft:Q", scale=alt.Scale(type="log"), title="Price per sq ft (Rs, log scale)"),
                       color=alt.Color("verdict:N", title="Verdict"),
                       tooltip=["source_id", "neighborhood", "property_type", "price_per_sqft", "expected_ppsf", "verdict"])
               .properties(height=380))
    st.altair_chart(scatter)

# data quality
with tab_quality:
    st.markdown("These listings are **not judged**: the price, price basis or area looks wrong (an extra zero, a per-aana "
                "price entered as a total, a mistyped area). Listing sites contain a lot of these, and leaving them in would "
                "distort every average.")
    q = D.data_quality_table(view)
    st.metric("Listings sent to 'check data'", f"{len(q):,}")
    if len(q):
        st.dataframe(q, hide_index=True, column_config={"url": LINK})
    c1, c2 = st.columns(2)
    c1.metric("Duplicate postings removed", f"{notes['duplicates_removed']:,}")
    c2.metric("Implausible areas left out", f"{notes['excluded_small_area']:,}")

#  price changes
with tab_changes:
    ch = D.changes_table(changes)
    if ch.empty:
        st.info("No price changes recorded yet. The scraper stores a new price only when a listing's price "
                "changes, so run it again on later days (a scheduled daily run works best) and changes will "
                "appear here.")
    else:
        st.dataframe(ch, hide_index=True, column_config={"url": LINK})

#  method
with tab_method:
    st.markdown(f"""
**Pipeline.** Listings are collected politely (robots.txt respected, 2 s between requests), cleaned (Nepali prices such as
*3 Crore 25 Lakh* and areas such as *4 aana 3 paisa* or *0-4-1-3* are converted to rupees and square feet), stored in SQLite,
and analysed. A new price-history row is written only when a listing's price changes.

**Fair price model.** A random forest predicts price per sq ft from property type, district, municipality, neighborhood
price level, area, rooms, road width, build year and title keywords (commercial, highway, plotting, building).
Every listing is scored by a model that never saw it (5-fold out-of-fold), so the gap is an honest signal.

**Model quality on this data:** R² (log price per sq ft) = **{metrics.get('r2_log', 'n/a')}**, typical miss
= **{metrics.get('median_abs_pct_error', 'n/a')}%**. With the current sensitivity a listing is flagged when it is more than
**{metrics.get('flag_if_gap_beyond_pct', ('?', '?'))[0]}%** above or **{metrics.get('flag_if_gap_beyond_pct', ('?', '?'))[1]}%** below
expectation (at the default sensitivity; the slider changes this instantly).

**Limits.** Sellers' price fields are noisy; the same property is often posted twice (duplicates are removed);
very few commercial or prime central plots exist, so their price premium is poorly learned and they are often
called overpriced. 99aana's data is a historical snapshot and is kept separate from the live source.
""")
