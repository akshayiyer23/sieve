"""Stage 3, scrape and summarize.

In: deduped companies with a website. Out: page texts, regex facts and a short summary.
Async httpx fetch of the homepage plus up to 3 same-site pages (services, about, careers,
contact), plain text via selectolax, regex facts with no model (24/7 or after-hours line,
emergency service, answering-service vendor, franchise name, online booking), then a cheap
model writes a factual summary using only the scraped text. No logic yet.
"""
