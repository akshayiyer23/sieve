"""sieve eval: compare hand labels to computed bands.

In: labels CSV (domain,label,note) labeled before looking at any scores. Out: accuracy, a
confusion matrix and every miss with its point breakdown. --holdout runs once with the points
table frozen. Tuning edits the points table only, never the labels. No logic yet.
"""
