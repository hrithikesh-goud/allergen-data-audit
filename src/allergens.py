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
