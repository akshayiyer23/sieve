"""Stage 5a, classify.

In: filter survivors with their evidence (pages, review texts, job titles, regex facts) and the
campaign rubric, sent verbatim. Out: for each rubric question, yes / no / no_evidence, plus a
word-for-word quote and its URL for every yes, plus a one-sentence summary.
Uses structured outputs with a pydantic schema. The model classifies; it never scores.
No logic yet.
"""
