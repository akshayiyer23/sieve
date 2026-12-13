"""Campaign config: load campaigns/<name>.yaml and its rubric, validate with pydantic.

A broken config must fail to load with an error that names the field to fix. Holds the points
table, bands, filters, model IDs, spend caps and the pilot block. No logic yet (stage 1).
"""
