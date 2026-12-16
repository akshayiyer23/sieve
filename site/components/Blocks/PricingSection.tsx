"use client"

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Check } from 'lucide-react'

// Every number comes from docs/results.md (first full run, 2026-12-14 to 2026-12-15).
// The repeat cost is the one estimate, and it is labeled as one.
const plans = [
    {
        name: 'sieve',
        description: 'Free and open source. You bring your own API keys and pay the providers directly.',
        price: '$0',
        priceNote: 'MIT license',
        features: [
            'Runs on your machine',
            'One YAML file + one rubric per campaign',
            'Spend caps on Claude, Apify and Apollo',
            'Dry run before every paid step',
        ],
        cta: 'View on GitHub',
        href: 'https://github.com/akshayiyer23/sieve',
        popular: false,
    },
    {
        name: 'The first real run',
        description: 'HVAC shops in 12 towns in New Jersey and New York City.',
        price: '$0.446',
        priceNote: 'Claude + Apify per kept company, plus 10 Apollo credits in all',
        features: [
            '310 sourced (Google Maps places)',
            '304 after dedup',
            '190 had a website',
            '176 sites read',
            '110 passed the filter',
            '110 scored',
            '20 kept (score 60+) and enriched',
            '10 Apollo credits used',
            '$8.91 in all, debugging re-runs included',
        ],
        cta: 'See the full numbers',
        href: 'https://github.com/akshayiyer23/sieve/blob/main/docs/results.md',
        popular: true,
        includesPrevious: 'Funnel',
    },
    {
        name: 'Repeating that run',
        description: 'Estimate: the cost of the last run of each step only, with no debugging re-runs.',
        price: '$6.05',
        priceNote: 'Estimated, plus 10 Apollo credits',
        features: [
            'Apify $3.5529 (measured)',
            'Claude $2.4947 (last run of each step)',
            'Apollo search is free; 1 credit per email match',
            '284 sourced companies never sent to Apollo',
        ],
        cta: 'Read the build log',
        href: 'https://github.com/akshayiyer23/sieve/blob/main/docs/build-log.md',
        popular: false,
        includesPrevious: 'Breakdown',
    },
]

export function PricingSection() {
    return (
        <section id="cost" className="py-24 sm:py-32 border bg-muted/40 rounded-xl">
            <div className="container mx-auto px-4 sm:px-6 lg:px-8">
                {/* Section Header */}
                <div className="mx-auto max-w-2xl text-center mb-12">
                    <Badge variant="outline" className="mb-4">Cost</Badge>
                    <h2 className="text-3xl font-bold tracking-tight sm:text-4xl mb-4">
                        What a run costs
                    </h2>
                    <p className="text-lg text-muted-foreground mb-8">
                        sieve is free. A run costs what Claude, Apify and Apollo charge. Run costs are measured; the repeat estimate is labeled.
                    </p>
                </div>

                {/* Pricing Cards */}
                <div className="mx-auto max-w-6xl">
                    <div>
                        <div className="grid lg:grid-cols-3">
                            {plans.map((plan, index) => (
                                <div
                                    key={index}
                                    className={`p-8 grid grid-rows-subgrid row-span-4 gap-6 ${plan.popular
                                        ? 'my-2 mx-4 rounded-xl bg-card border-transparent shadow-xl ring-1 ring-foreground/10 backdrop-blur'
                                        : 'my-2 mx-4 rounded-xl bg-muted border scale-99'
                                        }`}
                                >
                                    {/* Plan Header */}
                                    <div>
                                        <div className="text-lg font-medium tracking-tight mb-2">{plan.name}</div>
                                        <div className="text-muted-foreground text-balance text-sm">{plan.description}</div>
                                    </div>

                                    {/* Price */}
                                    <div>
                                        <div className="text-4xl font-bold mb-1">{plan.price}</div>
                                        <div className="text-muted-foreground text-sm">{plan.priceNote}</div>
                                    </div>

                                    {/* CTA Button */}
                                    <div>
                                        <Button
                                            className={`w-full cursor-pointer my-2 rounded-full h-9 px-4 ${plan.popular
                                                ? 'shadow-md border-[0.5px] border-white/25 shadow-black/20 bg-primary ring-1 ring-primary/15 text-primary-foreground hover:bg-primary/90'
                                                : 'shadow-sm shadow-black/15 border border-transparent bg-background ring-1 ring-foreground/10 hover:bg-muted/50'
                                                }`}
                                            variant={plan.popular ? 'default' : 'secondary'}
                                            render={<a href={plan.href} />}
                                            nativeButton={false}
                                        >
                                            {plan.cta}
                                        </Button>
                                    </div>


                                    {/* Features */}
                                    <div>
                                        <ul role="list" className="space-y-3 text-sm">
                                            {plan.includesPrevious && (
                                                <li className="flex items-center gap-3 font-medium">
                                                    {plan.includesPrevious}:
                                                </li>
                                            )}
                                            {plan.features.map((feature, featureIndex) => (
                                                <li key={featureIndex} className="flex items-center gap-3">
                                                    <Check className="text-muted-foreground size-4 flex-shrink-0" strokeWidth={2.5} />
                                                    <span>{feature}</span>
                                                </li>
                                            ))}
                                        </ul>
                                    </div>
                                </div>
                            ))}
                        </div>
                    </div>
                </div>
            </div>
        </section>
    )
}
