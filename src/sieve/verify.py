"""Stage 5b, the quote check.

In: classifier answers and the company's own scraped text and review texts. Out: verified answers.
Any yes whose quote is not found in that company's evidence becomes no_evidence. Counts
dropped quotes per company and per run. No logic yet.
"""
