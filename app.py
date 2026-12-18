"""Stage 5 - The Streamlit app.  Run:  streamlit run app.py

Pages:
  Check a product  - barcode (or name) in; allergens found, tags listed, mismatch warning, confidence out
  Overview         - interactive charts of the audit across all stored products
  Labelling        - build the hand-labelled test set from the label PHOTOS
"""
import plotly.express as px
import streamlit as st

from src.allergens import RULE_SETS
from src.app_logic import (REGION_NAMES, InvalidBarcode, ensure_indexes, lookup, product_images,
                           search_by_name)
from src.db import DatabaseUnavailableError, get_db
from src.evaluate import part_a_population
from src.labelling import queue_for, save_label

st.set_page_config(page_title="Allergen Data Audit", page_icon="🥜", layout="wide")
DISCLAIMER = ("**Not medical advice.** This is a student research tool. Tags and AI results can both be wrong. "
              "Always read the physical product label.")


@st.cache_resource
def database():
    db = get_db()  # raises DatabaseUnavailableError with a clear message if MongoDB is down
    ensure_indexes(db)
    return db


try:
    db = database()
except DatabaseUnavailableError as err:
    st.error(f"Database unavailable: {err}")
    st.stop()

page = st.sidebar.radio("Page", ["Check a product", "Overview", "Labelling"])
st.sidebar.caption("Data: Open Food Facts (ODbL) and USDA FoodData Central. Model: GLiNER.")


# ---------------------------------------------------------------------------
def show_result(doc: dict):
    st.subheader(f"{doc.get('product_name') or '(no name)'}  ·  {REGION_NAMES[doc['region']]}")
    st.caption(f"{doc.get('brand', '')}  ·  barcode {doc.get('barcode_raw', doc['barcode'])}")
    if doc["mismatch"]:
        st.error(f"⚠️ Possible missing allergen tag: **{', '.join(doc['missing_from_tags'])}** found in the "
                 "ingredient text but not in the Open Food Facts allergen tags.")
    else:
        st.success("No mismatch: every allergen the AI found in the text is also in the tags.")

    c1, c2, c3 = st.columns(3)
    c1.metric("Listed in tags", len(doc["tags"]))
    c2.metric("Found by AI (GLiNER)", len(doc["gliner"]["allergens"]))
    c3.metric("Lowest AI confidence", f"{doc['confidence']:.0%}")

    concepts_to_name = {v: k for k, v in RULE_SETS[doc["region"]].items()}
    rows = []
    for name in sorted(RULE_SETS[doc["region"]]):
        concept = RULE_SETS[doc["region"]][name]
        rows.append({"allergen": name,
                     "in tags": "✅" if name in doc["tags"] else "",
                     "keyword list": "✅" if name in doc["keyword"]["allergens"] else "",
                     "GLiNER": "✅" if name in doc["gliner"]["allergens"] else "",
                     "GLiNER confidence": doc["gliner"]["scores"].get(concept)})
    rows = [r for r in rows if r["in tags"] or r["keyword list"] or r["GLiNER"] or r["GLiNER confidence"]]
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch",
                     column_config={"GLiNER confidence": st.column_config.ProgressColumn(min_value=0, max_value=1)})
    with st.expander("Ingredient text and what the model highlighted"):
        st.write(doc["ingredients"])
        spans = [s for s in doc["gliner"]["spans"] if s["concept"]]
        if spans:
            st.write({s["text"]: f"{concepts_to_name.get(s['concept'], s['concept'])} ({s['score']:.0%})"
                      for s in spans})
    if "usda" in doc:
        with st.expander("Cross-check: manufacturer text from USDA FoodData Central"):
            st.write(doc["usda"]["ingredients"])
            st.write("Allergens GLiNER finds in the USDA text:", ", ".join(doc["usda"]["gliner"]) or "none")


if page == "Check a product":
    st.title("Is this product's allergen information complete?")
    st.info(DISCLAIMER)
    tab_code, tab_name = st.tabs(["By barcode", "By name"])
    with tab_code:
        code = st.text_input("Barcode", placeholder="e.g. 0049000006346")
        if st.button("Check", type="primary"):
            try:
                found = lookup(db, code)
            except InvalidBarcode as err:
                st.warning(str(err))  # validation message; no query was run
            else:
                if not found["results"]:
                    st.warning("This barcode is not in our stored sample of products.")
                for doc in found["results"]:
                    show_result(doc)
                st.caption(f"Lookup took {found['seconds']} s")
    with tab_name:
        name = st.text_input("Product name contains")
        if name:
            try:
                hits = search_by_name(db, name)
            except ValueError as err:
                st.warning(str(err))
            else:
                for h in hits:
                    st.write(f"`{h['barcode']}` · {h.get('product_name')} · {h.get('brand', '')} · {h['region']}")
                if not hits:
                    st.write("No products found.")

# ---------------------------------------------------------------------------
elif page == "Overview":
    st.title("Audit overview")
    preds = list(db["allergen_predictions"].find({}, {"region": 1, "mismatch": 1, "tags": 1, "missing_from_tags": 1,
                                                      "keyword_missing_from_tags": 1}))
    if not preds:
        st.warning("No predictions yet. Run: python -m src.extract --dataset us")
        st.stop()
    pop = part_a_population(preds)
    cols = st.columns(len(pop))
    for col, (region, v) in zip(cols, pop.items()):
        col.metric(f"{region.upper()} products", v["products"])
        col.metric("AI finds an allergen the tags miss", f"{v['gliner_mismatch_rate']:.1%}")
        col.metric("Keyword list finds one the tags miss", f"{v['keyword_mismatch_rate']:.1%}")
    rows = [{"region": r, "allergen": a, "products": n}
            for r, v in pop.items() for a, n in v["missing_from_tags_by_allergen"].items()]
    if rows:
        fig = px.bar(rows, x="allergen", y="products", color="region", barmode="group",
                     title="Allergens found in the text but missing from the tags (GLiNER)")
        st.plotly_chart(fig, width="stretch")
    st.caption("These are what the AI claims. How far to trust them is measured on the photo-labelled reference products "
               "(python -m src.evaluate).")

# ---------------------------------------------------------------------------
else:
    st.title("Labelling: build the ground truth")
    st.markdown("Look at the **photo** of the ingredient list and tick every allergen that is really there. "
                "The typed Open Food Facts text and GLiNER's answer are hidden on purpose, so they cannot bias you.")
    if db["label_sample"].count_documents({}) == 0:
        st.warning("No sample yet. Run: python -m src.labelling --sample --per-region 150 --overlap 25 "
                   "--labellers Hrithikesh Durga Shain")
        st.stop()
    labeller = st.sidebar.text_input("Your name (as used in the sample)", value="Hrithikesh")
    region = st.sidebar.selectbox("Region", ["us", "uk_ie"], format_func=REGION_NAMES.get)
    everything = st.sidebar.checkbox("Show the whole sample (working alone)")
    spot = st.sidebar.checkbox("Spot-check only (30 random products, to measure AI accuracy)")
    queue = queue_for(db, labeller, region, everything, spot_check=spot)
    done = db["labels"].count_documents({"labeller": labeller, "region": region})
    st.progress(done / (done + len(queue)) if done + len(queue) else 1.0,
                text=f"{done} labelled, {len(queue)} to go ({labeller}, {region})")
    if not queue:
        st.success("All done for this region. Run: python -m src.evaluate")
        st.stop()

    item = queue[0]
    pred = db["allergen_predictions"].find_one({"_id": item["_id"]}, {"barcode_raw": 1, "product_name": 1})
    code = pred.get("barcode_raw", item["barcode"])
    imgs = product_images(code)
    st.subheader(pred.get("product_name") or "(no name)")
    st.caption(f"Barcode {code} · {'shared product (everyone labels it)' if item['overlap'] else 'your product'}"
               f" · [open on Open Food Facts](https://world.openfoodfacts.org/product/{code})")
    left, right = st.columns([3, 2])
    with left:
        if imgs.get("image_ingredients_url"):
            st.image(imgs["image_ingredients_url"], caption="Ingredient list photo", width="stretch")
        else:
            st.warning("No ingredient photo. Check the product page link; if there is none, tick 'unreadable'.")
    with right:
        if imgs.get("image_front_url"):
            st.image(imgs["image_front_url"], caption="Front of pack", width=220)

    ai = item.get("ai_suggestion")
    if ai:
        st.info("🤖 **AI suggestion (pre-ticked below): check it against the photo before saving.** "
                f"AI read: \"{ai.get('ingredients_seen', '')}…\"" if ai.get("readable")
                else "🤖 The AI could not read an ingredient list in this photo. Check the photo yourself.")
    with st.form(key=f"label-{item['_id']}", clear_on_submit=True):
        names = sorted(RULE_SETS[region])
        st.write("**Allergens in the ingredient list** (not 'may contain')")
        grid = st.columns(3)
        pre = set(ai.get("allergens", [])) if ai else set()
        ticked = [n for i, n in enumerate(names)
                  if grid[i % 3].checkbox(n, value=n in pre, key=f"a-{item['_id']}-{n}")]
        traces = st.multiselect("'May contain' / 'made in a factory that handles' (scored separately)", names,
                                default=ai.get("may_contain", []) if ai else [])
        unreadable = st.checkbox("Photo missing or unreadable (left out of scoring)",
                                 value=bool(ai) and not ai.get("readable", True))
        note = st.text_input("Note (optional)")
        if st.form_submit_button("Save and next", type="primary"):
            try:
                save_label(db, labeller, item["_id"], ticked, traces, unreadable, note, ai_suggestion=ai)
            except ValueError as err:
                st.error(str(err))
            else:
                st.rerun()
