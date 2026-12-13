"""Stage 7, enrich (only now).

In: kept companies. Out: one contact per company (owner, president, founder, CEO or GM) with a
verified email. Apollo people search (0 credits) finds the person at the kept domain, then
people match (1 credit) reveals the email. Every response is cached, the credit cap is
enforced, and the run logs credits spent and enrichments avoided. Refuses any company that was
not scored and kept. No logic yet.
"""
