"use client"

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ShimmerButton } from "@/components/ui/shimmer-button"
import { FunnelVisual } from "@/components/Blocks/FunnelVisual"
import { motion, type Variants } from "motion/react"

const GITHUB_URL = "https://github.com/akshayiyer23/sieve"
const RESULTS_URL = "https://github.com/akshayiyer23/sieve/blob/main/docs/results.md"
// Set to the Loom embed URL (https://www.loom.com/embed/...) to replace the placeholder.
const LOOM_EMBED_URL = ""
const STATS = [
    "310 companies sourced",
    "20 kept",
    "10 Apollo credits",
    "$0.45 per kept lead",
    "0 of 13 bad leads kept",
]

// Animation variants for staggered children
const containerVariants: Variants = {
    hidden: { opacity: 0 },
    visible: {
        opacity: 1,
        transition: {
            staggerChildren: 0.15,
            delayChildren: 0.1,
        },
    },
}

const fadeUpVariants: Variants = {
    hidden: {
        opacity: 0,
        y: 20,
    },
    visible: {
        opacity: 1,
        y: 0,
        transition: {
            duration: 0.5,
            ease: "easeOut",  // Using named easing instead of custom bezier
        },
    },
}

const scaleInVariants: Variants = {
    hidden: {
        opacity: 0,
        scale: 0.95,
    },
    visible: {
        opacity: 1,
        scale: 1,
        transition: {
            duration: 0.5,
            ease: "easeOut",
        },
    },
}

const Hero = () => {
    return (
        <motion.div
            variants={containerVariants}
            initial="hidden"
            animate="visible"
        >
            {/* Badge */}
            <motion.div
                className="flex items-center justify-center"
                variants={fadeUpVariants}
            >
                <Badge className="h-auto text-sm font-medium px-4 py-2 " variant={'outline'}>
                    Open source · MIT license
                </Badge>
            </motion.div>

            {/* Hero Text */}
            <div className="text-center mt-8">
                <motion.h1
                    className="text-4xl font-bold tracking-tight text-balance text-gray-900 dark:text-white sm:text-6xl"
                    variants={fadeUpVariants}
                >
                    Qualify every lead before you pay to enrich it.
                </motion.h1>
                <motion.p
                    className="mt-6 text-lg leading-8 text-gray-600 dark:text-gray-400 max-w-3xl mx-auto"
                    variants={fadeUpVariants}
                >
                    sieve reads every company&apos;s website, scores it against your ICP with a quoted reason for every point, and only then finds emails.
                </motion.p>
            </div>

            {/* Hero Actions */}
            <motion.div
                className="my-6 mb-5 flex flex-col items-center justify-center gap-4 sm:flex-row"
                variants={fadeUpVariants}
            >
                <a href={GITHUB_URL}>
                    <ShimmerButton>View on GitHub</ShimmerButton>
                </a>
                <Button
                    variant="outline"
                    className="rounded-full h-12 px-6 text-base"
                    render={<a href={RESULTS_URL} />}
                    nativeButton={false}
                >
                    See a real run
                </Button>
            </motion.div>

            {/* Stat row: first-run numbers from docs/results.md */}
            <motion.ul
                className="mb-12 flex flex-wrap items-center justify-center gap-x-4 gap-y-1 text-sm text-muted-foreground sm:gap-x-3"
                variants={fadeUpVariants}
            >
                {STATS.map((stat, i) => (
                    <li key={stat} className="flex items-center gap-3">
                        {i > 0 && <span aria-hidden="true" className="hidden sm:inline">·</span>}
                        <span>{stat}</span>
                    </li>
                ))}
            </motion.ul>

            {/* The first run's funnel; the Loom demo replaces it once LOOM_EMBED_URL is set */}
            <motion.div
                className="relative"
                variants={scaleInVariants}
            >
                {LOOM_EMBED_URL ? (
                    <div className="relative aspect-video w-full overflow-hidden rounded-md border shadow-lg">
                        <iframe
                            src={LOOM_EMBED_URL}
                            title="sieve demo"
                            className="absolute inset-0 size-full"
                            allowFullScreen
                        />
                    </div>
                ) : (
                    <FunnelVisual />
                )}
            </motion.div>

        </motion.div>
    )
}

export default Hero