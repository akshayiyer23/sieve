"""Stage 5c-d, score, band and confidence, all in code.

In: verified answers and data facts (review count, rating, hiring posts, regex facts).
Out: score, a readable breakdown string, band and confidence.
Fit points plus timing points (timing capped) from the campaign points table; any disqualifier
sets the score to 0. Band from the score thresholds, confidence from evidence completeness.
Example breakdown: "residential +20 | 140 reviews +10 | hiring dispatcher +30 = 60".
No logic yet.
"""
