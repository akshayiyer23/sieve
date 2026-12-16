"use client"

import { Badge } from '@/components/ui/badge'
import { Globe, MessageSquareQuote } from "lucide-react"
import { motion } from "motion/react"

// One kept lead from the first run, anonymized: no company or person name, email or phone.
// The review-count and rating rows show the rule that earned the points, not the exact figures,
// so the shop can't be looked up from them. The website quote is word for word; the review is
// paraphrased.
const breakdown = [
    { label: "Residential HVAC", points: 20, kind: "fit" },
    { label: "20–500 Google reviews", points: 10, kind: "fit" },
    { label: "Rating 3.5 or higher", points: 10, kind: "fit" },
    { label: "Review about a missed call", points: 20, kind: "timing" },
    { label: "After-hours gap", points: 15, kind: "timing" },
    { label: "No online booking", points: 10, kind: "timing" },
]
const total = breakdown.reduce((sum, row) => sum + row.points, 0)

export function LeadCloseUp() {
    return (
        <section id="lead" className="max-w-7xl mx-auto pb-24 sm:pb-32">
            <motion.div
                className="text-center mb-12"
                initial={{ opacity: 0, y: 30 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, amount: 0.5 }}
                transition={{ duration: 0.6, ease: [0.22, 1, 0.36, 1] }}
            >
                <h2 className="text-4xl md:text-5xl font-bold mb-4 text-neutral-800 dark:text-neutral-100">
                    One lead, up close
                </h2>
                <p className="text-lg md:text-xl text-neutral-600 dark:text-neutral-400 max-w-3xl mx-auto">
                    A kept lead from the first run, as it comes out of sieve. Every point has a reason, and the
                    score is plain addition.
                </p>
            </motion.div>

            <div className="mx-auto max-w-5xl rounded-xl border bg-muted/40 p-6 sm:p-8">
                <div className="flex flex-wrap items-start justify-between gap-4 border-b pb-6">
                    <div>
                        <p className="text-lg font-semibold">HVAC shop, Toms River NJ</p>
                        <p className="text-sm text-muted-foreground">Kept by the cut · confidence high</p>
                    </div>
                    <div className="text-right">
                        <p className="text-4xl font-bold tabular-nums">{total}</p>
                        <p className="text-xs text-muted-foreground">score, computed in code</p>
                    </div>
                </div>

                <div className="grid gap-8 pt-6 lg:grid-cols-2">
                    {/* Score breakdown */}
                    <div>
                        <p className="mb-3 text-sm font-medium">Score breakdown</p>
                        <table className="w-full text-sm">
                            <tbody>
                                {breakdown.map((row) => (
                                    <tr key={row.label} className="border-b border-dashed last:border-0">
                                        <td className="py-2">{row.label}</td>
                                        <td className="py-2 text-xs text-muted-foreground">{row.kind}</td>
                                        <td className="py-2 text-right font-medium tabular-nums">+{row.points}</td>
                                    </tr>
                                ))}
                            </tbody>
                            <tfoot>
                                <tr className="border-t">
                                    <td className="pt-3 font-semibold" colSpan={2}>Total</td>
                                    <td className="pt-3 text-right font-semibold tabular-nums">{total}</td>
                                </tr>
                            </tfoot>
                        </table>
                    </div>

                    {/* Evidence, first line, next action */}
                    <div className="space-y-5">
                        <div>
                            <p className="mb-3 text-sm font-medium">Evidence</p>
                            <div className="space-y-3">
                                <figure className="rounded-lg border bg-background p-4">
                                    <figcaption className="mb-2 flex items-center gap-2 text-xs text-muted-foreground">
                                        <Globe className="size-4" /> Website · after-hours gap · +15
                                    </figcaption>
                                    <blockquote className="text-sm">
                                        &ldquo;If it&apos;s after hours or the weekend, please leave a message and one of our
                                        technicians will get back to you as soon as possible.&rdquo;
                                    </blockquote>
                                </figure>
                                <figure className="rounded-lg border bg-background p-4">
                                    <figcaption className="mb-2 flex items-center gap-2 text-xs text-muted-foreground">
                                        <MessageSquareQuote className="size-4" /> Google review · missed call · +20
                                    </figcaption>
                                    <p className="text-sm">Calls to the office went unanswered.</p>
                                    <p className="mt-1 text-xs text-muted-foreground">(paraphrased from a Google review)</p>
                                </figure>
                            </div>
                        </div>

                        <div>
                            <p className="mb-2 text-sm font-medium">First line</p>
                            <p className="rounded-lg border bg-background p-4 text-sm">
                                Quick question: who picks up calls in Toms River when every tech is out on a job?
                            </p>
                        </div>

                        <div className="flex items-center gap-3">
                            <p className="text-sm font-medium">next_action</p>
                            <Badge variant="outline" className="font-mono">email (verify first)</Badge>
                        </div>
                    </div>
                </div>
            </div>
        </section>
    )
}
