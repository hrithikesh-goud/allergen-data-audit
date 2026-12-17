"""The allergen rules we audit against.

US: 9 major allergens (FALCPA, with sesame added by the FASTER Act 2021).
UK/EU: 14 allergens (EU Regulation 1169/2011, retained in UK law).
Values are the Open Food Facts allergen tags for each allergen.
"""

US_ALLERGENS = {
    "milk": "en:milk",
    "egg": "en:eggs",
    "fish": "en:fish",
    "shellfish": "en:crustaceans",
    "tree nuts": "en:nuts",
    "peanuts": "en:peanuts",
    "wheat": "en:gluten",
    "soy": "en:soybeans",
    "sesame": "en:sesame-seeds",
}

UK_EU_ALLERGENS = {
    "cereals containing gluten": "en:gluten",
    "crustaceans": "en:crustaceans",
    "eggs": "en:eggs",
    "fish": "en:fish",
    "peanuts": "en:peanuts",
    "soybeans": "en:soybeans",
    "milk": "en:milk",
    "nuts": "en:nuts",
    "celery": "en:celery",
    "mustard": "en:mustard",
    "sesame": "en:sesame-seeds",
    "sulphites": "en:sulphur-dioxide-and-sulphites",
    "lupin": "en:lupin",
    "molluscs": "en:molluscs",
}

# The 5 allergens regulated in the UK/EU but not in the US list - the interesting comparison
UK_EU_ONLY = sorted(set(UK_EU_ALLERGENS) - {"crustaceans", "eggs", "fish", "peanuts", "soybeans", "milk", "nuts",
                                            "sesame", "cereals containing gluten"})


# ---------------------------------------------------------------------------
# Stage 4: one shared vocabulary for the extractors
# ---------------------------------------------------------------------------
# The US list and the UK/EU list use different names for the same thing
# ("egg" vs "eggs", "soy" vs "soybeans", "tree nuts" vs "nuts"). The extractors
# work with one internal "concept" name, then translate back to each list's names.

US_TO_CONCEPT = {
    "milk": "milk", "egg": "egg", "fish": "fish", "shellfish": "crustaceans",
    "tree nuts": "tree_nuts", "peanuts": "peanuts", "wheat": "wheat", "soy": "soy", "sesame": "sesame",
}
UK_TO_CONCEPT = {
    "cereals containing gluten": "gluten_cereals", "crustaceans": "crustaceans", "eggs": "egg", "fish": "fish",
    "peanuts": "peanuts", "soybeans": "soy", "milk": "milk", "nuts": "tree_nuts", "celery": "celery",
    "mustard": "mustard", "sesame": "sesame", "sulphites": "sulphites", "lupin": "lupin", "molluscs": "molluscs",
}
RULE_SETS = {"us": US_TO_CONCEPT, "uk_ie": UK_TO_CONCEPT, "usda": US_TO_CONCEPT}

# Keyword baseline: the words a careful person would search for. Matched as whole words,
# with an optional plural "s"/"es". This is deliberately simple - it is the baseline.
_WHEAT = ["wheat", "semolina", "durum", "farina", "spelt", "bulgur", "couscous", "einkorn", "emmer", "kamut"]
KEYWORDS = {
    "milk": ["milk", "butter", "buttermilk", "cream", "cheese", "whey", "casein", "caseinate", "lactose",
             "yogurt", "yoghurt", "ghee", "curd", "lactalbumin", "milkfat", "milk fat"],
    "egg": ["egg", "albumin", "albumen", "ovalbumin", "lysozyme", "mayonnaise", "meringue"],
    "fish": ["fish", "anchovy", "anchovies", "salmon", "tuna", "cod", "pollock", "haddock", "tilapia",
             "sardine", "mackerel", "trout", "herring", "hake"],
    "crustaceans": ["shrimp", "prawn", "crab", "lobster", "crayfish", "krill", "langoustine", "crustacean"],
    "molluscs": ["clam", "mussel", "oyster", "scallop", "squid", "octopus", "snail", "cuttlefish", "mollusc"],
    # Coconut is NOT included: the FDA removed it from the tree-nut list in its January 2025 guidance.
    "tree_nuts": ["almond", "cashew", "walnut", "pecan", "hazelnut", "pistachio", "macadamia", "brazil nut",
                  "pine nut", "praline", "nuts", "filbert"],
    "peanuts": ["peanut", "groundnut", "arachis"],
    "wheat": _WHEAT,
    "gluten_cereals": _WHEAT + ["barley", "rye", "oat", "oats", "malt", "triticale", "gluten"],
    "soy": ["soy", "soya", "soybean", "edamame", "tofu", "miso", "tempeh"],
    "sesame": ["sesame", "tahini", "tahina"],
    "celery": ["celery", "celeriac"],
    "mustard": ["mustard"],
    "sulphites": ["sulphite", "sulfite", "metabisulphite", "metabisulfite", "bisulphite", "bisulfite",
                  "sulphur dioxide", "sulfur dioxide", "e220", "e221", "e222", "e223", "e224", "e226", "e227", "e228"],
    "lupin": ["lupin", "lupine"],
}

# GLiNER labels: plain-English names of the entity types we ask the model to find.
# GLiNER is "zero-shot": it reads these names and finds matching spans with no training.
GLINER_LABELS = {
    "milk": "milk or dairy ingredient",
    "egg": "egg ingredient",
    "fish": "fish",
    "crustaceans": "crustacean shellfish",
    "molluscs": "mollusc",
    "tree_nuts": "tree nut",
    "peanuts": "peanut",
    "wheat": "wheat",
    "gluten_cereals": "gluten-containing cereal",
    "soy": "soy ingredient",
    "sesame": "sesame",
    "celery": "celery",
    "mustard": "mustard",
    "sulphites": "sulphite preservative",
    "lupin": "lupin",
}
# "Decoy" labels: give the model a better home for look-alikes such as "coconut milk"
# or "almond-flavoured", so they are not forced into an allergen label. Decoys are never allergens.
GLINER_DECOY_LABELS = ["plant-based milk alternative", "flavouring"]


def concepts_for(dataset: str) -> list:
    """The internal concept names that apply under one dataset's rules."""
    return sorted(set(RULE_SETS[dataset].values()))


def to_rule_names(concepts, dataset: str) -> list:
    """Translate concept names back to the official names of one rule set (e.g. egg -> eggs for UK)."""
    concepts = set(concepts)
    return sorted(name for name, concept in RULE_SETS[dataset].items() if concept in concepts)
