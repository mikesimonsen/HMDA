"""Rate-type analysis — Fixed vs ARM.

HMDA has no explicit fixed/adjustable flag. The rate type is derived from
``intro_rate_period`` (the number of months until the first rate adjustment):

  * a populated number  -> ARM  (hybrid ARMs like 5/1, 7/1, plus variable
    HELOCs and other loans with an introductory rate that later resets)
  * ``NA`` / blank       -> Fixed (no scheduled rate change)
  * ``Exempt``           -> Exempt (small filers under the partial reporting
    exemption — cannot be classified either way)

This is restricted to originated loans (``action_taken='1'``): the fixed/ARM
distinction is only meaningful for loans that actually closed, and most
non-originated applications leave ``intro_rate_period`` blank, which would
otherwise inflate the "Fixed" bucket. Restricting to originations keeps the
"Fixed" count honest.

The derivation validates well against known market behavior: ARM share falls
to ~8% in 2020-2021 (ultra-low rates, borrowers locked fixed) and spikes to
~20-22% in 2022-2025 (rates rose, borrowers shifted to ARMs).
"""

from .db import query
from .geographic import _load_county_lookup


RATE_TYPE_LABELS = {
    "Fixed": "Fixed-rate",
    "ARM": "ARM / adjustable",
    "Exempt": "Exempt",
}

# Display order for stacked charts (largest, conceptual order).
RATE_TYPE_ORDER = ["Fixed", "ARM", "Exempt"]

LOAN_TYPE_LABELS = {"1": "Conventional", "2": "FHA", "3": "VA", "4": "USDA/RHS"}

LOAN_PURPOSE_LABELS = {
    "1": "Purchase",
    "2": "Home Improvement",
    "31": "Refinance",
    "32": "Cash-out Refinance",
    "4": "Other",
    "5": "Not Applicable",
}

# Shared SQL fragment: classify a row into Fixed / ARM / Exempt.
RATE_TYPE_CASE = """
    CASE
        WHEN intro_rate_period = 'Exempt' THEN 'Exempt'
        WHEN intro_rate_period IN ('NA', '') THEN 'Fixed'
        ELSE 'ARM'
    END
"""


def national_cube():
    """Originations grouped by (year, loan_type, loan_purpose, rate_type).

    Carries interest-rate sums so the frontend can compute the Fixed-vs-ARM
    rate spread per slice without a second pass.
    """
    rows = query(f"""
        SELECT
            activity_year as y,
            loan_type as t,
            loan_purpose as p,
            {RATE_TYPE_CASE} as rt,
            COUNT(*) as c,
            SUM(CAST(loan_amount AS REAL)) as s,
            SUM(CASE WHEN interest_rate NOT IN ('Exempt', 'NA', '')
                THEN CAST(interest_rate AS REAL) ELSE 0 END) as r,
            SUM(CASE WHEN interest_rate NOT IN ('Exempt', 'NA', '')
                THEN 1 ELSE 0 END) as rc
        FROM hmda
        WHERE action_taken = '1'
        GROUP BY activity_year, loan_type, loan_purpose, rt
    """)
    for row in rows:
        row["s"] = round(row["s"])
        row["r"] = round(row["r"], 2)
    return rows


def state_cube():
    """State originations grouped by (year, state, rate_type)."""
    rows = query(f"""
        SELECT
            activity_year as y,
            state_code as state,
            {RATE_TYPE_CASE} as rt,
            COUNT(*) as c,
            SUM(CAST(loan_amount AS REAL)) as s
        FROM hmda
        WHERE action_taken = '1' AND state_code != '' AND state_code != 'NA'
        GROUP BY activity_year, state_code, rt
    """)
    for row in rows:
        row["s"] = round(row["s"])
    return rows


def county_cube(top_n=200):
    """Top-N counties by origination count, grouped by (year, fips, rate_type).

    State is derived from the county FIPS prefix (matches the Geographic tab).
    """
    _, fips_to_state = _load_county_lookup()
    rows = query(f"""
        SELECT
            activity_year as y,
            county_code as fips,
            {RATE_TYPE_CASE} as rt,
            COUNT(*) as c,
            SUM(CAST(loan_amount AS REAL)) as s
        FROM hmda
        WHERE action_taken = '1' AND county_code IN (
            SELECT county_code FROM hmda
            WHERE action_taken = '1' AND county_code != '' AND county_code != 'NA'
            GROUP BY county_code
            ORDER BY COUNT(*) DESC
            LIMIT ?
        )
        GROUP BY activity_year, county_code, rt
    """, [top_n])
    for row in rows:
        row["s"] = round(row["s"])
        row["state"] = fips_to_state.get(row["fips"][:2], "")
    return rows


def generate():
    # County names live in geographic.json; the frontend reuses them.
    return {
        "national_cube": national_cube(),
        "state_cube": state_cube(),
        "county_cube": county_cube(),
        "order": RATE_TYPE_ORDER,
        "labels": {
            "rate_type": RATE_TYPE_LABELS,
            "loan_type": LOAN_TYPE_LABELS,
            "loan_purpose": LOAN_PURPOSE_LABELS,
        },
    }
