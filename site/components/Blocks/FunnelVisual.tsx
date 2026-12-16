"use client"

import { motion } from "motion/react"

// The first run's funnel, from docs/results.md. Bar widths are to scale against the 310 sourced;
// bars don't shrink, and the track's right padding leaves room for the number.
const steps = [
    { value: 310, label: "sourced", unit: "companies" },
    { value: 304, label: "after dedup", unit: "companies" },
    { value: 190, label: "had a website", unit: "companies" },
    { value: 110, label: "scored", unit: "companies" },
    { value: 20, label: "kept", unit: "companies" },
    { value: 10, label: "Apollo credits", unit: "credits" },
]
const MAX = steps[0].value

export function FunnelVisual() {
    return (
        <div className="w-full rounded-md border bg-muted/40 p-6 shadow-lg sm:p-10">
            <div className="mb-6 flex flex-wrap items-baseline justify-between gap-2">
                <p className="text-sm font-medium">The first run, step by step</p>
                <p className="text-xs text-muted-foreground">HVAC shops in 12 towns in New Jersey and New York City</p>
            </div>
            <ol className="space-y-3">
                {steps.map((step, i) => (
                    <li key={step.label} className="grid grid-cols-[7.5rem_1fr] items-center gap-3 sm:grid-cols-[10rem_1fr]">
                        <span className="text-right text-sm text-muted-foreground">{step.label}</span>
                        <div className="flex min-w-0 items-center gap-3 pr-12">
                            <motion.div
                                className={
                                    step.unit === "credits"
                                        ? "h-8 flex-none rounded-md bg-neutral-400 dark:bg-neutral-500"
                                        : "h-8 flex-none rounded-md bg-neutral-800 dark:bg-neutral-200"
                                }
                                initial={{ width: 0 }}
                                whileInView={{ width: `${(step.value / MAX) * 100}%` }}
                                viewport={{ once: true, amount: 0.5 }}
                                transition={{ duration: 0.8, delay: 0.3 + i * 0.12, ease: [0.22, 1, 0.36, 1] }}
                                style={{ minWidth: 4 }}
                            />
                            <span className="shrink-0 text-sm font-semibold tabular-nums">{step.value}</span>
                        </div>
                    </li>
                ))}
            </ol>
            <p className="mt-6 text-xs text-muted-foreground">
                Apollo was called only for the 20 kept companies: 10 credits in all. The other 284 were never sent.
            </p>
        </div>
    )
}
