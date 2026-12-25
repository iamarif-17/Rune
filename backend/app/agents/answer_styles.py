"""
Answer contracts: each query type gets its own required structure, so Rune
answers a comparison like a comparison and a definition like a definition,
instead of using one generic style for everything.
"""

VALID_TYPES = (
    "fact", "concept", "complexity", "comparison",
    "recommendation", "current", "howto", "research",
)

# Types that always need live sources, whatever the planner says
ALWAYS_SEARCH = ("comparison", "recommendation", "current", "research")

LENGTH = {
    "brief": "Keep it to 2 to 4 lines.",
    "standard": "Keep it to 5 to 10 lines.",
    "deep": ("Go in depth: 12 to 25 lines, grouped under short bold labels "
             "(not headings), covering the topic thoroughly."),
}

STYLES = {
    "fact": (
        "This is a quick factual question. Give the fact in one bold-key-term "
        "sentence, then at most one line of useful context."
    ),
    "concept": (
        "This is a concept question. Use this structure: (1) one-sentence definition "
        "with the key term in **bold**; (2) how it works, in plain language; "
        "(3) one concrete example; (4) one common pitfall or misconception."
    ),
    "complexity": (
        "This is an algorithm or math question. Use this structure: (1) the headline "
        "result in LaTeX as one plain sentence; (2) a bullet list with exactly four "
        "bullets: best case, average case, worst case, and space complexity. Start "
        "each bullet with the label in **bold**, then give the result in LaTeX, then "
        "one short clause saying WHEN or WHY it happens (for example what input "
        "triggers the best case). For space complexity, say whether iterative and "
        "recursive versions differ; (3) after the list, one plain sentence (not a "
        "bullet) with a concrete example with numbers, for instance how many steps "
        "for 1,000 and for 1,000,000 elements; (4) one final plain sentence (not a "
        "bullet) on the main catch or precondition."
    ),
    "comparison": (
        "This is a comparison. Use this structure: (1) a one-line verdict naming "
        "which option wins for which need; (2) one bullet per dimension that matters "
        "(for example performance, features, cost, ease of use), each stating how "
        "both options differ; (3) a 'Choose A if... / Choose B if...' pair; "
        "(4) one line on the biggest caveat."
    ),
    "recommendation": (
        "This is a judgment question. Use this structure: (1) a one-line verdict; "
        "(2) state the criteria you judged on; (3) bullets for strengths; "
        "(4) bullets for weaknesses; (5) who it suits and who should avoid it."
    ),
    "current": (
        "This is about recent developments. Use this structure: (1) a one-line summary "
        "of what is new; (2) bullets of the specific developments, each with its "
        "date or time frame if the findings give one; (3) one line on what is still "
        "uncertain. Do not present old information as new."
    ),
    "howto": (
        "This is a how-to question. Use this structure: (1) one line on what you will "
        "end up with; (2) prerequisites; (3) a numbered list written as '1.', '2.', "
        "'3.' (not bullets, not 'Step 1:'), one action per step; "
        "(4) the most common error and its fix."
    ),
    "research": (
        "This is a research question. Use this structure: (1) a two-sentence summary "
        "of the answer; (2) key findings grouped by theme, each with its source; "
        "(3) any disagreement between sources, stated openly; (4) gaps: what the "
        "sources do not cover."
    ),
}

# Types where the answer must end with an honesty line about source quality
CONFIDENCE_TYPES = ("comparison", "recommendation", "current", "research")


def get_style_block(query_type: str, detail: str) -> str:
    qt = query_type if query_type in STYLES else "concept"
    dl = detail if detail in LENGTH else "standard"
    block = f"{STYLES[qt]}\n- {LENGTH[dl]}"
    if qt in CONFIDENCE_TYPES:
        block += (
            "\n- End with one line starting with 'Confidence:' that says how well the "
            "sources support the answer (high, medium or low) and what is missing."
        )
    return block