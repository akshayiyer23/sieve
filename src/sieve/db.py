"""DuckDB storage: one database file per campaign at data/<campaign>.duckdb.

Every stage reads its inputs from and writes its outputs to this file, so runs are resumable
(a stage skips rows it already finished) and auditable (a run ledger records each stage's
counts, spend and errors). No logic yet (stage 1).
"""
