"use client";

import { cn } from "@/lib/utils";
import {
    Calculator,
    DatabaseZap,
    Filter,
    Github,
    Quote,
    ShieldCheck,
} from "lucide-react";
import { motion } from "motion/react";

export function FeaturesSection() {
    const features = [
        {
            title: "Scores before it enriches",
            description:
                "Every company is read and scored first. Only the ones that make the cut are sent to Apollo, so you pay for contacts you will actually email.",
            icon: <Filter />,
        },
        {
            title: "Quoted evidence for every point",
            description:
                "Each point comes with a word-for-word quote and its URL. Code checks the quote against the company's own pages and reviews, and drops it if it isn't there.",
            icon: <Quote />,
        },
        {
            title: "Code computes the score, not the AI",
            description:
                "Claude answers fixed yes/no questions. Plain code adds up the points from your campaign file, and every row shows its breakdown.",
            icon: <Calculator />,
        },
        {
            title: "Never pays twice",
            description: "Every enrichment response is cached by provider, endpoint and a hash of the inputs. Re-runs skip what is already done.",
            icon: <DatabaseZap />,
        },
        {
            title: "Spend caps and a dry run",
            description: "Claude, Apify and Apollo each have a cap. Every paid step lists its planned calls and cost, and asks before it spends.",
            icon: <ShieldCheck />,
        },
        {
            title: "Open source",
            description:
                "MIT licensed. Runs on your machine with your own keys. A new campaign is one YAML file and one rubric.",
            icon: <Github />,
        },
    ];
    return (
        <div id="features" className="max-w-7xl mx-auto py-16">
            <motion.div
                className="text-center mb-16"
                initial={{ opacity: 0, y: 30 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, amount: 0.5 }}
                transition={{ duration: 0.6, ease: [0.22, 1, 0.36, 1] }}
            >
                <h2 className="text-4xl md:text-5xl font-bold mb-4 text-neutral-800 dark:text-neutral-100">
                    What sieve does differently
                </h2>
                <p className="text-lg md:text-xl text-neutral-600 dark:text-neutral-400 max-w-3xl mx-auto">
                    Most lists are enriched first and qualified second. sieve does it the other way round.
                </p>
            </motion.div>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 relative z-10">
                {features.map((feature, index) => (
                    <Feature key={feature.title} {...feature} index={index} />
                ))}
            </div>
        </div>
    );
}

const Feature = ({
    title,
    description,
    icon,
    index,
}: {
    title: string;
    description: string;
    icon: React.ReactNode;
    index: number;
}) => {
    return (
        <motion.div
            className={cn(
                "flex flex-col lg:border-r  py-10 relative group/feature dark:border-neutral-800",
                (index === 0 || index === 3) && "lg:border-l dark:border-neutral-800",
                index < 3 && "lg:border-b dark:border-neutral-800"
            )}
            initial={{ opacity: 0, y: 40 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true, amount: 0.3 }}
            transition={{
                duration: 0.5,
                delay: index * 0.15,
                ease: [0.22, 1, 0.36, 1],
            }}
        >
            {index < 3 && (
                <div className="opacity-0 group-hover/feature:opacity-100 transition duration-200 absolute inset-0 h-full w-full bg-linear-to-t from-neutral-100 dark:from-neutral-800 to-transparent pointer-events-none" />
            )}
            {index >= 3 && (
                <div className="opacity-0 group-hover/feature:opacity-100 transition duration-200 absolute inset-0 h-full w-full bg-linear-to-b from-neutral-100 dark:from-neutral-800 to-transparent pointer-events-none" />
            )}
            <div className="mb-4 relative z-10 px-10 text-neutral-600 dark:text-neutral-400 group-hover/feature:text-primary group-hover/feature:scale-101 transition duration-200">
                {icon}
            </div>
            <div className="text-lg font-bold mb-2 relative z-10 px-10">
                <div className="absolute left-0 inset-y-0 h-6 group-hover/feature:h-8 w-1 rounded-tr-full rounded-br-full bg-neutral-300 dark:bg-neutral-700 group-hover/feature:bg-primary transition-all duration-200 origin-center" />
                <span className="group-hover/feature:translate-x-2 transition duration-200 inline-block text-neutral-800 dark:text-neutral-100">
                    {title}
                </span>
            </div>
            <p className="text-sm text-neutral-600 dark:text-neutral-300 max-w-xs relative z-10 px-10">
                {description}
            </p>
        </motion.div>
    );
};
