# Real Estate Price Intelligence System (Nepal)

Scrapes property listings from gharghaderi.com and 99aana.com, normalises Nepali
price/area units (crore/lakh, ropani-aana-paisa-daam), stores them in SQLite and
tracks price changes over time.

## Dashboard

The project includes an interactive Streamlit dashboard for exploring Nepal's real estate market.

![Real Estate Dashboard](docs/dashboard.png)

**Dashboard features:**
- Property prices by district and neighborhood
- Overpriced and underpriced listing detection
- Adjustable sensitivity controls
- Data quality inspection
- Historical property price changes
- Explanation of the pricing methodology

## Tuning
    python tune_model.py          # compares neighborhood-smoothing settings with out-of-fold scoring
    python run_analysis.py --z-flag 2.0   # how many typical errors away counts as over/underpriced

## Run
    pip install -r requirements.txt
    python run_scrape.py --sites gharghaderi --max-pages 5 --delay 2
    python run_scrape.py --sites gharghaderi --max-pages 2 --details 20   # also read detail pages
    python run_analysis.py --source gharghaderi
    python -m pytest

## Data notes
- A bare area number with no unit is read as aana if below 200 (`11` = 11 aana) and as sq ft otherwise (`1069.50`); flagged in `area_unit_assumed`.
- Gharghaderi "Date" is often a bulk-update date (many listings share 2025-04-06); use listing ID as the age proxy.
- Apartments/flats are priced per sq ft on built-up area; houses and land on land area.
- 99aana is a historical snapshot (newest listing Feb 2024); its titles sometimes disagree with the address in the text.
- Build years are Bikram Sambat; `built_year_ce` = BS - 57.
- Owner names, phone numbers and emails are never collected.
- Over/underpriced verdicts use the model's own typical error (robust sigma of out-of-fold residuals); gaps beyond 3x are sent to "check data", not called deals.
- Outliers are judged against the district AND (when it has >= 5 listings) the neighborhood, so a cheap area is not mistaken for typos.
- The same property is often posted twice; duplicates (same type, place, area and price) are collapsed to the newest posting before analysis.
- "Underpriced" means cheaper than similar listings in the data, not a guaranteed bargain: land quality, road access and legal status are not in the listings. Commercial/main-road plots are few, so their premium is poorly learned and they are often called "overpriced".
- Model tuning on 1,397 Gharghaderi listings: smoothing 1.0 gave R2 0.707 / typical error 14.2%; calibration slope 1.01 at
  every setting, so the model does not flatten prime areas. Flagging beyond 1.5 typical errors marked ~20% of listings
  (fatter tails than a normal distribution), so the default is 2.0.
- Parsing corrections (an area re-read) rewrite old history totals; they are never recorded as price changes, and
  movements within one day are ignored by the price-change report.
