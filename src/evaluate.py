"""Stage 6b - Evaluation: how good are the tags, the keyword list and GLiNER?

Run:  python -m src.evaluate          -> reports/results.md, reports/results.json, reports/figures/*.png

Part A (no labels needed): on ALL products, how often does each method find an allergen the tags do not list?
Part B (reference labels): recall and precision of each method against the label photos, per allergen.
Part C:                    agreement between labellers (Cohen's kappa) on the shared products.
Part D:                    US products matched with USDA: does the manufacturer text agree with the OFF tags?

Recall is the main measure: a missed allergen (false negative) can hurt someone; a false alarm only annoys.
"""
import argparse
import json
import logging
import random
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from src.allergens import RULE_SETS, UK_EU_ONLY, to_rule_names
from src.db import get_db

log = logging.getLogger(__name__)
METHODS = ["tags", "keyword", "gliner"]
OUT = Path("reports")


# ---------------------------------------------------------------------------
# Small, testable maths
# ---------------------------------------------------------------------------

def prf(tp: int, fp: int, fn: int) -> dict:
    """Precision = of what we flagged, how much was right. Recall = of what was really there, how much we found."""
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (2 * precision * recall / (precision + recall)) if precision and recall else None
    r = lambda x: round(x, 3) if x is not None else None  # noqa: E731
    return {"tp": tp, "fp": fp, "fn": fn, "precision": r(precision), "recall": r(recall), "f1": r(f1)}


def score_method(gold: dict, predicted: dict, allergens: list) -> dict:
    """gold/predicted: {product_id: set of allergen names}. Returns per-allergen and overall (micro) scores."""
    per = {}
    totals = [0, 0, 0]
    for a in allergens:
        tp = sum(1 for p in gold if a in gold[p] and a in predicted[p])
        fp = sum(1 for p in gold if a not in gold[p] and a in predicted[p])
        fn = sum(1 for p in gold if a in gold[p] and a not in predicted[p])
        per[a] = {**prf(tp, fp, fn), "support": tp + fn}
        totals = [totals[0] + tp, totals[1] + fp, totals[2] + fn]
    return {"per_allergen": per, "micro": prf(*totals)}


def bootstrap_recall_ci(gold: dict, predicted: dict, n: int = 1000, seed: int = 42) -> list:
    """95% confidence interval for overall recall: resample the products with replacement 1,000 times."""
    ids = list(gold)
    if not ids:
        return [None, None]
    rng, values = random.Random(seed), []
    for _ in range(n):
        tp = fn = 0
        for p in (rng.choice(ids) for _ in ids):
            tp += len(gold[p] & predicted[p])
            fn += len(gold[p] - predicted[p])
        if tp + fn:
            values.append(tp / (tp + fn))
    values.sort()
    if not values:
        return [None, None]
    return [round(values[int(0.025 * len(values))], 3), round(values[int(0.975 * len(values)) - 1], 3)]


def cohen_kappa(a: list, b: list) -> float | None:
    """Agreement between two labellers beyond what chance alone would give. 1 = perfect, 0 = chance level."""
    if len(a) != len(b) or not a:
        return None
    n = len(a)
    observed = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    expected = pa * pb + (1 - pa) * (1 - pb)
    if expected == 1:
        return 1.0
    return round((observed - expected) / (1 - expected), 3)


# ---------------------------------------------------------------------------
# Loading the data
# ---------------------------------------------------------------------------

def method_predictions(pred: dict, threshold: float | None = None) -> dict:
    """The allergen set each method gives one product. A different GLiNER threshold can be applied
    afterwards because the scores of weaker spans were stored too."""
    gliner = set(pred["gliner"]["allergens"])
    if threshold is not None:
        concepts = [c for c, s in pred["gliner"]["scores"].items() if s >= threshold]
        gliner = set(to_rule_names(concepts, pred["region"]))
    return {"tags": set(pred["tags"]), "keyword": set(pred["keyword"]["allergens"]), "gliner": gliner}


def label_sources(labels: list) -> dict:
    """How many products have a human label and how many rely on the AI only (reported honestly)."""
    human = {x["prediction_id"] for x in labels if not x["labeller"].lower().endswith("(auto)")}
    ai_only = {x["prediction_id"] for x in labels} - human
    return {"human_labelled_products": len(human), "ai_only_products": len(ai_only)}


def gold_labels(labels: list) -> dict:
    """One answer per product. An 'adjudicated' label (agreed after discussing a disagreement) wins;
    otherwise the first label saved for that product is used. Unreadable photos are left out."""
    by_product = defaultdict(list)
    for lab in labels:
        by_product[lab["prediction_id"]].append(lab)
    gold = {}
    for pid, labs in by_product.items():
        adjudicated = [x for x in labs if x["labeller"].lower() == "adjudicated"]
        human = [x for x in labs if not x["labeller"].lower().endswith("(auto)")]   # a person beats the AI
        pool = adjudicated or human or labs
        chosen = min(pool, key=lambda x: x["labelled_at"])
        if not chosen["unreadable"]:
            gold[pid] = set(chosen["allergens"])
    return gold


# ---------------------------------------------------------------------------
# The four parts
# ---------------------------------------------------------------------------

def part_a_population(preds: list) -> dict:
    out = {}
    for region in ("us", "uk_ie"):
        rows = [p for p in preds if p["region"] == region]
        if not rows:
            continue
        missing = defaultdict(int)
        for p in rows:
            for a in p["missing_from_tags"]:
                missing[a] += 1
        out[region] = {
            "products": len(rows),
            "gliner_mismatch_rate": round(sum(p["mismatch"] for p in rows) / len(rows), 3),
            "keyword_mismatch_rate": round(sum(bool(p["keyword_missing_from_tags"]) for p in rows) / len(rows), 3),
            "products_with_any_tag": round(sum(bool(p["tags"]) for p in rows) / len(rows), 3),
            "missing_from_tags_by_allergen": dict(sorted(missing.items(), key=lambda kv: -kv[1])),
        }
        if region == "uk_ie":
            uk_only = sum(1 for p in rows if set(p["missing_from_tags"]) & set(UK_EU_ONLY))
            out[region]["products_missing_a_uk_only_allergen"] = uk_only
    return out


def part_b_labelled(preds_by_id: dict, gold: dict) -> dict:
    out = {}
    for region in ("us", "uk_ie"):
        g = {pid: s for pid, s in gold.items() if pid.startswith(region + ":") and pid in preds_by_id}
        if not g:
            continue
        allergens = sorted(RULE_SETS[region])
        res = {"labelled_products": len(g), "methods": {}, "threshold_sweep": {}}
        for m in METHODS:
            predicted = {pid: method_predictions(preds_by_id[pid])[m] for pid in g}
            res["methods"][m] = score_method(g, predicted, allergens)
            res["methods"][m]["recall_95ci"] = bootstrap_recall_ci(g, predicted)
        # How often do the existing tags miss at least one real allergen?
        tags = {pid: set(preds_by_id[pid]["tags"]) for pid in g}
        with_allergen = [pid for pid in g if g[pid]]
        res["tags_miss_rate"] = {
            "products_with_a_true_allergen": len(with_allergen),
            "products_where_tags_miss_one": sum(1 for pid in with_allergen if g[pid] - tags[pid]),
        }
        for t in (0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9):
            predicted = {pid: method_predictions(preds_by_id[pid], t)["gliner"] for pid in g}
            res["threshold_sweep"][str(t)] = score_method(g, predicted, allergens)["micro"]
        out[region] = res
    return out


def part_c_agreement(labels: list) -> dict:
    by_product = defaultdict(dict)
    for lab in labels:
        if not lab["unreadable"] and lab["labeller"].lower() != "adjudicated":
            by_product[lab["prediction_id"]][lab["labeller"]] = set(lab["allergens"])
    names = sorted({n for d in by_product.values() for n in d})
    out = {}
    for x, y in combinations(names, 2):
        both = [pid for pid, d in by_product.items() if x in d and y in d]
        a, b = [], []
        for pid in both:
            for allergen in sorted(RULE_SETS[pid.split(":", 1)[0]]):  # one yes/no decision per allergen
                a.append(int(allergen in by_product[pid][x]))
                b.append(int(allergen in by_product[pid][y]))
        out[f"{x} vs {y}"] = {"shared_products": len(both), "kappa": cohen_kappa(a, b)}
    return out


def part_d_usda(preds: list) -> dict:
    rows = [p for p in preds if "usda" in p]
    if not rows:
        return {}
    disagree = [p for p in rows if set(p["usda"]["gliner"]) != set(p["gliner"]["allergens"])]
    usda_not_tagged = [p for p in rows if set(p["usda"]["gliner"]) - set(p["tags"])]
    return {"matched_products": len(rows),
            "gliner_off_text_vs_usda_text_disagree": len(disagree),
            "usda_text_allergen_missing_from_off_tags": len(usda_not_tagged)}


# ---------------------------------------------------------------------------
# Report and charts
# ---------------------------------------------------------------------------

def make_figures(results: dict):
    import matplotlib
    matplotlib.use("Agg")  # draw to files, no window
    import matplotlib.pyplot as plt
    import pandas as pd
    import seaborn as sns

    figs = OUT / "figures"
    figs.mkdir(parents=True, exist_ok=True)
    made = []
    for region, res in results.get("labelled", {}).items():
        rows = [{"allergen": a, "method": m, "recall": v["recall"]}
                for m in METHODS for a, v in res["methods"][m]["per_allergen"].items() if v["support"]]
        if not rows:
            continue
        df = pd.DataFrame(rows)
        plt.figure(figsize=(9, 4.5))
        sns.barplot(data=df, x="allergen", y="recall", hue="method", palette="colorblind")
        plt.title(f"Recall per allergen, {region.upper()} (AI reference-labelled products)")
        plt.ylim(0, 1.05)
        plt.xticks(rotation=30, ha="right")
        plt.tight_layout()
        path = figs / f"recall_per_allergen_{region}.png"
        plt.savefig(path, dpi=150)
        plt.close()
        made.append(str(path))

        sweep = pd.DataFrame([{"threshold": float(t), "precision": v["precision"], "recall": v["recall"]}
                              for t, v in res["threshold_sweep"].items()])
        plt.figure(figsize=(5.5, 4))
        plt.plot(sweep["threshold"], sweep["recall"], marker="o", label="recall")
        plt.plot(sweep["threshold"], sweep["precision"], marker="s", label="precision")
        plt.xlabel("GLiNER confidence threshold")
        plt.title(f"GLiNER threshold trade-off, {region.upper()}")
        plt.legend()
        plt.ylim(0, 1.05)
        plt.tight_layout()
        path = figs / f"threshold_sweep_{region}.png"
        plt.savefig(path, dpi=150)
        plt.close()
        made.append(str(path))
    return made


def write_markdown(results: dict) -> str:
    L = ["# Evaluation results", "", "Generated by `python -m src.evaluate`.", ""]
    L += ["## A. All products (no labels): text allergens missing from the tags", "",
          "| Region | Products | GLiNER mismatch rate | Keyword mismatch rate | Products with any tag |",
          "|---|---|---|---|---|"]
    for r, v in results["population"].items():
        L.append(f"| {r} | {v['products']} | {v['gliner_mismatch_rate']:.1%} | {v['keyword_mismatch_rate']:.1%} "
                 f"| {v['products_with_any_tag']:.1%} |")
    L += ["", "These rates are what each method *claims*; Part B shows how far to trust them.", ""]
    for region, res in results.get("labelled", {}).items():
        L += [f"## B. Labelled products, {region} ({res['labelled_products']} products with a readable photo)", "",
              "| Method | Recall (95% CI) | Precision | F1 |", "|---|---|---|---|"]
        for m in METHODS:
            mi = res["methods"][m]["micro"]
            ci = res["methods"][m]["recall_95ci"]
            L.append(f"| {m} | {mi['recall']} ({ci[0]}–{ci[1]}) | {mi['precision']} | {mi['f1']} |")
        t = res["tags_miss_rate"]
        L += ["", f"Existing tags miss at least one real allergen in **{t['products_where_tags_miss_one']} of "
                  f"{t['products_with_a_true_allergen']}** products that contain one.", "",
              "| Allergen | Support | Tags recall | Keyword recall | GLiNER recall |", "|---|---|---|---|---|"]
        for a in sorted(RULE_SETS[region]):
            s = res["methods"]["tags"]["per_allergen"][a]["support"]
            rec = [res["methods"][m]["per_allergen"][a]["recall"] for m in METHODS]
            L.append(f"| {a} | {s} | " + " | ".join("–" if x is None else str(x) for x in rec) + " |")
        L.append("")
    if results.get("agreement"):
        L += ["## C. Labeller agreement (Cohen's kappa)", "", "| Pair | Shared products | Kappa |", "|---|---|---|"]
        for pair, v in results["agreement"].items():
            L.append(f"| {pair} | {v['shared_products']} | {v['kappa']} |")
        L.append("")
    else:
        L += ["## C. Labeller agreement", "", "Not available: kappa needs at least two people to label the same "
              "products.", ""]
    src = results.get("label_sources", {})
    if src.get("ai_only_products"):
        L += ["## Where the reference labels came from", "",
              f"- Products labelled by a person: {src['human_labelled_products']}",
              f"- Products labelled by the AI only (Gemini reading the photo, not checked by a person): "
              f"{src['ai_only_products']}",
              "- Agreement between the person and the AI on the products both labelled is in Part C "
              "(the 'Gemini (auto)' pair).", ""]
    ai = results.get("ai_assisted", {})
    if ai.get("labels"):
        L += ["## Labelling method", "", f"{ai['labels']} labels were AI-assisted (a vision model read the "
              f"ingredient photo and pre-filled the answer; a person checked it against the photo). The person "
              f"corrected the AI on {ai['changed_by_human']} of them "
              f"({ai['changed_by_human'] / ai['labels']:.0%}).", ""]
    if results.get("usda"):
        u = results["usda"]
        L += ["## D. Cross-check with USDA manufacturer text (US)", "",
              f"- Matched products: {u['matched_products']}",
              f"- GLiNER gives a different allergen set on the USDA text than on the OFF text: "
              f"{u['gliner_off_text_vs_usda_text_disagree']}",
              f"- USDA text contains an allergen the OFF tags do not list: "
              f"{u['usda_text_allergen_missing_from_off_tags']}", ""]
    return "\n".join(L)


def evaluate(db) -> dict:
    preds = list(db["allergen_predictions"].find({}))
    if not preds:
        raise RuntimeError("allergen_predictions is empty. Run: python -m src.extract --dataset us")
    labels = list(db["labels"].find({}))
    preds_by_id = {p["_id"]: p for p in preds}
    results = {
        "population": part_a_population(preds),
        "labelled": part_b_labelled(preds_by_id, gold_labels(labels)) if labels else {},
        "agreement": part_c_agreement(labels) if labels else {},
        "usda": part_d_usda(preds),
        "label_count": len(labels),
        "label_sources": label_sources(labels),
        "ai_assisted": {
            "labels": sum(1 for x in labels if x.get("ai_assisted")),
            "changed_by_human": sum(1 for x in labels if x.get("ai_changed")),
        },
        "model": preds[0].get("model"),
    }
    return results


def main():
    argparse.ArgumentParser(description="Evaluate the three methods").parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    results = evaluate(get_db())
    OUT.mkdir(exist_ok=True)
    (OUT / "results.json").write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    md = write_markdown(results)
    (OUT / "results.md").write_text(md, encoding="utf-8")
    figures = make_figures(results)
    print(md)
    print("\nSaved reports/results.md, reports/results.json" + (f" and {len(figures)} figures" if figures else ""))
    if not results["labelled"]:
        print("No hand labels yet: Part B is empty. Label products in the app (Labelling page), then re-run.")


if __name__ == "__main__":
    main()
