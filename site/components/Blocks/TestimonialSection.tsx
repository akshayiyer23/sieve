import { Marquee } from "@/components/ui/marquee"
import { Globe, MessageSquareQuote } from "lucide-react"

import { cn } from "@/lib/utils"

// Real evidence from the first run, with company and person names left out. Website quotes are
// word for word (each passed the quote check). Review evidence is a short paraphrase of the theme,
// never the review's text, so it can't be searched back to a shop.
const reviews = [
    {
        where: "HVAC shop, Toms River NJ",
        source: "Google review · missed calls",
        kind: "review",
        body: "Calls to the office went unanswered.",
    },
    {
        where: "HVAC shop, Morristown NJ",
        source: "Website · after-hours gap",
        kind: "site",
        body: "Hours Mon–Fri · 7:00 AM–4:00 PM Emergency service available after hours.",
    },
    {
        where: "HVAC shop, Astoria NY",
        source: "Google review · missed calls",
        kind: "review",
        body: "Left messages and waited a week with no call back.",
    },
    {
        where: "HVAC shop, Toms River NJ",
        source: "Website · after-hours gap",
        kind: "site",
        body: "If it's after hours or the weekend, please leave a message and one of our technicians will get back to you as soon as possible.",
    },
    {
        where: "HVAC shop, Toms River NJ",
        source: "Google review · missed calls",
        kind: "review",
        body: "Had to call several times before anyone called back.",
    },
    {
        where: "HVAC shop, Staten Island NY",
        source: "Website · after-hours gap",
        kind: "site",
        body: "OFFICE Hours Monday - Friday: 8 am - 4 pm Saturday - Sunday: Closed",
    },
    {
        where: "HVAC shop, Brooklyn NY",
        source: "Google review · missed calls",
        kind: "review",
        body: "Calls were never returned.",
    },
    {
        where: "HVAC shop, Bronx NY",
        source: "Website · after-hours gap",
        kind: "site",
        body: "Hours Monday - Friday 8:30am - 4:45pm Emergency Services Available",
    },
]

const firstRow = reviews.slice(0, reviews.length / 2)
const secondRow = reviews.slice(reviews.length / 2)

const ReviewCard = ({
    where,
    source,
    kind,
    body,
}: {
    where: string
    source: string
    kind: string
    body: string
}) => {
    const Icon = kind === "review" ? MessageSquareQuote : Globe
    return (
        <figure
            className={cn(
                "relative h-full w-64 cursor-pointer overflow-hidden rounded-xl border p-4",
                // light styles
                "border-gray-950/10 bg-muted/40",
                // dark styles
                "dark:border-gray-50/10 dark:bg-gray-50/10"
            )}
        >
            <div className="flex flex-row items-center gap-2">
                <div className="bg-muted flex size-12 shrink-0 items-center justify-center rounded-full">
                    <Icon className="size-5 text-muted-foreground" />
                </div>
                <div className="flex flex-col">
                    <figcaption className="text-sm font-medium dark:text-white">
                        {where}
                    </figcaption>
                    <p className="text-xs font-medium dark:text-white/40">{source}</p>
                </div>
            </div>
            {kind === "review" ? (
                <>
                    <p className="mt-2 text-sm">{body}</p>
                    <p className="mt-1 text-xs text-muted-foreground">(paraphrased from a Google review)</p>
                </>
            ) : (
                <blockquote className="mt-2 text-sm">&ldquo;{body}&rdquo;</blockquote>
            )}
        </figure>
    )
}

export function TestimonialSection() {
    return (
        <div id="testimonials" className="max-w-7xl mx-auto py-24 sm:py-32">
            <div className="text-center mb-16">
                <h2 className="text-4xl md:text-5xl font-bold mb-4 text-neutral-800 dark:text-neutral-100">
                    What sieve found
                </h2>
                <p className="text-lg md:text-xl text-neutral-600 dark:text-neutral-400 max-w-3xl mx-auto">
                    Evidence from the first run, a campaign for HVAC shops in New Jersey and New York City. Website quotes are word for word, as code found them on the company&apos;s own site. Review evidence is paraphrased.
                </p>
            </div>
            <div className="relative flex w-full flex-col items-center justify-center overflow-hidden gap-2">
                <Marquee pauseOnHover className="[--duration:20s]">
                    {firstRow.map((review) => (
                        <ReviewCard key={review.body} {...review} />
                    ))}
                </Marquee>
                <Marquee reverse pauseOnHover className="[--duration:20s]">
                    {secondRow.map((review) => (
                        <ReviewCard key={review.body} {...review} />
                    ))}
                </Marquee>
                <div className="from-background pointer-events-none absolute inset-y-0 left-0 w-1/4 bg-linear-to-r"></div>
                <div className="from-background pointer-events-none absolute inset-y-0 right-0 w-1/4 bg-linear-to-l"></div>
            </div>
        </div>
    )
}
