"use client"

import { Badge } from '@/components/ui/badge'
import { motion } from "motion/react"

// Commands from src/sieve/cli.py and an excerpt of campaigns/example.yaml / example.rubric.md.
const steps = [
    { cmd: 'uv sync', note: 'install' },
    { cmd: 'cp .env.example .env', note: 'ANTHROPIC_API_KEY, APIFY_TOKEN, APOLLO_API_KEY' },
    { cmd: 'uv run sieve source --campaign example --pilot --dry-run', note: 'plan + cost, calls nothing' },
    { cmd: 'uv run sieve source --campaign example --pilot', note: 'Google Maps + job posts, asks first' },
    { cmd: 'uv run sieve scrape --campaign example --pilot', note: 'read each website, write summaries' },
    { cmd: 'uv run sieve filter --campaign example --pilot --show', note: 'free rules, then a cheap model' },
    { cmd: 'uv run sieve score --campaign example --pilot --show', note: 'classify, check quotes, score in code' },
    { cmd: 'uv run sieve cut --campaign example --pilot', note: 'keep the top N at the threshold' },
    { cmd: 'uv run sieve enrich --campaign example --pilot --dry-run', note: 'Apollo plan and credits' },
    { cmd: 'uv run sieve export --campaign example --pilot', note: 'first lines, leads.csv, report.md' },
]

const campaignYaml = `name: example
offer: |
  Online booking for independent dental practices.
rubric: example.rubric.md

target_count: 20
score_threshold: 60

points:
  fit:
    general_dentistry: 20
    review_count_20_500: 10
    rating_3_5_plus: 10
  timing:
    cap: 60
    hiring_phone_staff: 30
    phone_complaint_reviews: 20
    phone_only_booking: 15
  disqualifiers:
    - has_online_booking
    - dso_or_chain

limits:
  max_llm_usd_per_run: 1.00
  max_apify_usd_per_run: 2.00
  max_apollo_credits_per_run: 25`

const rubricMd = `### phone_complaint_reviews
Does at least one review complain about
reaching the office by phone?
- Yes: "nobody answers", "on hold forever",
  "never called back".
- No: reviews are present and none mention it.
- no_evidence: no review texts were provided.

### phone_only_booking
Is calling the only way to book an appointment?
- Yes: "call to schedule", with no booking
  tool on the pages provided.
- No: patients can pick a time slot
  themselves online.`

const Block = ({ title, children }: { title: string; children: React.ReactNode }) => (
    <div className="rounded-xl border bg-muted/40 p-6 min-w-0">
        <div className="text-sm font-medium mb-4">{title}</div>
        {children}
    </div>
)

export function HowToUseSection() {
    return (
        <section id="how-to-use" className="py-24 sm:py-32">
            <motion.div
                className="mx-auto max-w-2xl text-center mb-12"
                initial={{ opacity: 0, y: 30 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, amount: 0.5 }}
                transition={{ duration: 0.6, ease: [0.22, 1, 0.36, 1] }}
            >
                <Badge variant="outline" className="mb-4">Quickstart</Badge>
                <h2 className="text-4xl md:text-5xl font-bold mb-4 text-neutral-800 dark:text-neutral-100">
                    How to use it
                </h2>
                <p className="text-lg md:text-xl text-neutral-600 dark:text-neutral-400">
                    Start with the pilot: one town, one search, about 10 companies. Every paid step prints its plan and asks before it spends.
                </p>
            </motion.div>

            <div className="grid gap-6 lg:grid-cols-2 lg:items-start">
                <Block title="1. Run the pipeline">
                    <ol className="space-y-3">
                        {steps.map((s) => (
                            <li key={s.cmd} className="min-w-0">
                                <code className="block whitespace-pre-wrap break-words rounded-md bg-background px-3 py-2 font-mono text-xs sm:text-sm border">
                                    {s.cmd}
                                </code>
                                <span className="mt-1 block text-xs text-muted-foreground">{s.note}</span>
                            </li>
                        ))}
                    </ol>
                </Block>
                <div className="grid gap-6 min-w-0">
                    <p className="text-sm text-muted-foreground">
                        Example config (dental practices). The HVAC run used a private config.
                    </p>
                    <Block title="2. campaigns/<name>.yaml: the ICP and the points">
                        <pre className="whitespace-pre-wrap break-words rounded-md bg-background p-4 font-mono text-xs sm:text-sm border">{campaignYaml}</pre>
                    </Block>
                    <Block title="3. campaigns/<name>.rubric.md: the yes/no questions">
                        <pre className="whitespace-pre-wrap break-words rounded-md bg-background p-4 font-mono text-xs sm:text-sm border">{rubricMd}</pre>
                    </Block>
                </div>
            </div>
        </section>
    )
}
