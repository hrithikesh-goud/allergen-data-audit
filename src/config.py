"""Project settings, read from the .env file (never hard-coded in the scripts)."""
import os

from dotenv import load_dotenv

load_dotenv()  # reads .env in the project folder, if it exists

# ---------- MongoDB ----------
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
DB_NAME = os.getenv("DB_NAME", "allergen_audit")

# One raw collection per dataset (one dataset per team member)
COLLECTIONS = {
    "us": "raw_off_us",     # Dataset 1 - Open Food Facts, United States (Hrithikesh)
    "usda": "raw_usda",     # Dataset 2 - USDA FoodData Central Branded Foods (Durga)
    "uk_ie": "raw_off_uk",  # Dataset 3 - Open Food Facts, UK and Ireland (Shain)
}

# ---------- Open Food Facts (datasets 1 and 3) ----------
# Open Food Facts asks every app to identify itself: AppName/Version (ContactEmail)
OFF_USER_AGENT = os.getenv("OFF_USER_AGENT", "AllergenDataAudit/0.1 (student project)")
OFF_SEARCH_URL = "https://world.openfoodfacts.org/api/v2/search"

# Which countries each Open Food Facts dataset covers (English-language labels)
OFF_REGIONS = {
    "us": ["united-states"],
    "uk_ie": ["united-kingdom", "ireland"],
}

# Only ask the API for the fields we need (smaller, faster responses)
OFF_FIELDS = [
    "code",
    "product_name",
    "brands",
    "ingredients_text",
    "ingredients_text_en",
    "allergens_tags",
    "traces_tags",
    "categories_tags",
    "countries_tags",
    "lang",
]

# Search API limit is 10 requests per minute, so wait 7 seconds between pages
OFF_PAGE_SIZE = 100
OFF_SECONDS_BETWEEN_PAGES = 7

# ---------- USDA FoodData Central (dataset 2) ----------
USDA_API_KEY = os.getenv("USDA_API_KEY", "DEMO_KEY")  # DEMO_KEY only allows ~30 requests an hour
USDA_SEARCH_URL = "https://api.nal.usda.gov/fdc/v1/foods/search"
USDA_PAGE_SIZE = 200                 # the API's maximum page size
USDA_SECONDS_BETWEEN_PAGES = 4       # limit is 1,000 requests an hour, so 4 s is very safe
# Search terms used to collect a broad mix of packaged foods
USDA_QUERIES = ["snack", "cereal", "cookie", "chocolate", "bread", "sauce", "cheese", "crackers", "soup", "candy"]
