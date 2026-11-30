import sqlite3
import pandas as pd

pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 30)
pd.set_option("display.max_colwidth", 45)

con = sqlite3.connect("data/listings.db")

print("== counts ==")
print(pd.read_sql("""SELECT property_type, listing_type, COUNT(*) AS n,
                     SUM(price_npr IS NOT NULL) AS with_price,
                     SUM(area_sqft IS NOT NULL) AS with_area,
                     SUM(detail_fetched) AS with_detail
                     FROM listings GROUP BY property_type, listing_type""", con))

print("\n== detail pages that were fetched ==")
print(pd.read_sql("""SELECT source_id, property_type, price_npr, area_sqft, price_per_sqft,
                     bedrooms, bathrooms, floors, built_year_ce, views, listed_date, area_unit_assumed
                     FROM listings WHERE detail_fetched=1""", con))

print("\n== suspicious rows ==")
print(pd.read_sql("""SELECT source_id, price_text, price_npr, area_text, price_per_sqft, location_raw
                     FROM listings WHERE source_id IN ('10178','10195')""", con))

print("\n== highest and lowest price per sq ft ==")
print(pd.read_sql("""SELECT source_id, property_type, price_text, area_text, price_per_sqft
                     FROM listings WHERE price_per_sqft IS NOT NULL
                     ORDER BY price_per_sqft DESC LIMIT 5""", con))
print(pd.read_sql("""SELECT source_id, property_type, price_text, area_text, price_per_sqft
                     FROM listings WHERE price_per_sqft IS NOT NULL
                     ORDER BY price_per_sqft ASC LIMIT 5""", con))