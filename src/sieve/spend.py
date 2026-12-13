"""Spend caps and the dry run.

Tracks dollars (Claude, Apify) and credits (Apollo) per run against the campaign limits, stops
before a call would cross a cap, and lists every planned paid call with its estimated cost
before anything runs. No logic yet (stage 1).
"""
