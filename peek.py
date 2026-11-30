import sqlite3
import pandas as pd

pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 30)

con = sqlite3.connect("data/listings.db")
df = pd.read_sql("""
    SELECT source_id, property_type, listing_type, price_npr, area_sqft,
           price_per_sqft, bedrooms, bathrooms, neighborhood, district, detail_fetched
    FROM listings
""", con)

print(len(df), "listings")
print(df.head(15))
print(pd.read_sql("SELECT COUNT(*) AS price_rows FROM price_history", con))