"""Stage 6, cut.

In: scored companies. Out: the cut table: every scored company, with kept = true for the top
target_count at or above score_threshold (ties broken by review count). Only kept companies
may ever reach stage 7; enrich checks this table and refuses anything else.
"""

from __future__ import annotations

from sieve import db
from sieve.config import Campaign


def cut(con, campaign: Campaign) -> dict:
    rows = con.execute("""
        SELECT s.company_id, s.score FROM scores s JOIN companies c USING (company_id)
        ORDER BY s.score DESC, c.review_count DESC NULLS LAST, s.company_id
    """).fetchall()
    out, kept = [], 0
    for rank, (company_id, score) in enumerate(rows, 1):
        if score < campaign.score_threshold:
            out.append([company_id, rank, score, False, f"below the threshold of {campaign.score_threshold}"])
        elif kept >= campaign.target_count:
            out.append([company_id, rank, score, False, f"over target_count ({campaign.target_count})"])
        else:
            kept += 1
            out.append([company_id, rank, score, True, "kept"])
    con.execute("BEGIN")
    try:
        con.execute("DELETE FROM cut_list")
        if out:
            con.executemany("INSERT INTO cut_list VALUES (?, ?, ?, ?, ?, ?)", [[*r, db.now()] for r in out])
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return {"scored": len(rows), "at_threshold": sum(r[2] >= campaign.score_threshold for r in out),
            "kept": kept}


def kept_ids(con) -> list[str]:
    return [r[0] for r in con.execute("SELECT company_id FROM cut_list WHERE kept ORDER BY rank").fetchall()]
