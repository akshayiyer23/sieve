"use client"

import { Card } from '@/components/ui/card';

// What sieve is built with, as plain text (no third-party logos). Repeated so the scroll loop has no gap.
const builtWith = ['Claude', 'Apify', 'Apollo', 'DuckDB', 'Python'] as const
const row = [...builtWith, ...builtWith]

export function LogoCarousel() {
  return (
    <section className="pb-12 sm:pb-16 lg:pb-20 pt-24">
      <div className="container mx-auto px-4 sm:px-6 lg:px-8">
        <div className="text-center">
          <p className="font-medium text-muted-foreground mb-8">
            Built with
          </p>

          {/* Logo Carousel with Fade Effect */}
          <div className="relative">
            {/* Left Fade */}
            <div className="absolute left-0 top-0 bottom-0 w-20 bg-linear-to-r from-background to-transparent z-10 pointer-events-none" />

            {/* Right Fade */}
            <div className="absolute right-0 top-0 bottom-0 w-20 bg-linear-to-l from-background to-transparent z-10 pointer-events-none" />

            {/* Logo Container */}
            <div className="overflow-hidden">
              <div className="flex animate-logo-scroll space-x-8 sm:space-x-12">
                {/* First set */}
                {row.map((name, index) => (
                  <Card
                    key={`first-${index}`}
                    className="shrink-0 flex items-center justify-center h-16 w-40 rounded-xl border border-neutral-300 dark:border-neutral-700 shadow-none bg-transparent ring-0"
                  >
                    <span className="text-neutral-800 dark:text-neutral-100 text-lg font-semibold whitespace-nowrap">
                      {name}
                    </span>
                  </Card>
                ))}
                {/* Second set for seamless loop - identical to first */}
                {row.map((name, index) => (
                  <Card
                    key={`second-${index}`}
                    className="shrink-0 flex items-center justify-center h-16 w-40 rounded-xl border border-neutral-300 dark:border-neutral-700 shadow-none bg-transparent ring-0"
                  >
                    <span className="text-neutral-800 dark:text-neutral-100 text-lg font-semibold whitespace-nowrap">
                      {name}
                    </span>
                  </Card>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}
