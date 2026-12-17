"""Logic behind the Streamlit app, kept separate from the page layout so it can be tested with pytest."""
import re
import time

from src.config import OFF_USER_AGENT
from src.http_utils import get_json

OFF_PRODUCT_URL = "https://world.openfoodfacts.org/api/v2/product/{code}"
REGION_NAMES = {"us": "United States (9 allergens)", "uk_ie": "UK and Ireland (14 allergens)"}


class InvalidBarcode(ValueError):
    """The user typed something that cannot be a barcode."""


def validate_barcode(text: str) -> str:
    """Check the input BEFORE touching the database: empty or non-numeric input never runs a query."""
    text = (text or "").strip().replace(" ", "")
    if not text:
        raise InvalidBarcode("Please enter a barcode.")
    if not text.isdigit():
        raise InvalidBarcode("A barcode contains digits only (for example 0049000006346).")
    if not 6 <= len(text) <= 14:
        raise InvalidBarcode("A barcode is usually 8, 12 or 13 digits long.")
    return text.lstrip("0")  # the same normalisation the cleaning step used for _id


def lookup(db, barcode_text: str) -> dict:
    """Return the stored predictions for one barcode (US and/or UK) and how long the lookup took."""
    barcode = validate_barcode(barcode_text)
    start = time.perf_counter()
    docs = list(db["allergen_predictions"].find({"barcode": barcode}))  # indexed field, so this is fast
    return {"barcode": barcode, "results": docs, "seconds": round(time.perf_counter() - start, 3)}


def search_by_name(db, text: str, limit: int = 10) -> list:
    text = (text or "").strip()
    if len(text) < 3:
        raise ValueError("Type at least 3 letters of the product name.")
    pattern = re.escape(text)
    return list(db["allergen_predictions"].find({"product_name": {"$regex": pattern, "$options": "i"}},
                                                {"product_name": 1, "brand": 1, "barcode": 1, "region": 1})
                .limit(limit))


def product_images(barcode_raw: str, session=None) -> dict:
    """Ask Open Food Facts for the label photos of one product (used by the labelling page)."""
    try:
        data = get_json(OFF_PRODUCT_URL.format(code=barcode_raw),
                        {"fields": "image_ingredients_url,image_front_url,product_name"},
                        headers={"User-Agent": OFF_USER_AGENT}, session=session, retries=2)
    except Exception:  # noqa: BLE001 - the page must still work without photos
        return {}
    return data.get("product", {}) or {}


def ensure_indexes(db):
    """Indexes make the app's lookups fast (the plan's success criterion is under 2 seconds)."""
    db["allergen_predictions"].create_index("barcode")
    db["allergen_predictions"].create_index([("region", 1), ("mismatch", 1)])
