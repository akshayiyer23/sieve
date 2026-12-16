import { BookOpenIcon, CircleDollarSignIcon, GaugeIcon, PlusIcon, QuoteIcon, ShapesIcon } from 'lucide-react'

import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from '@/components/ui/accordion'

export function FaqSection() {
    const items = [
        {
            icon: CircleDollarSignIcon,
            title: 'What does a run cost?',
            content:
                'sieve is free; you pay Claude, Apify and Apollo directly with your own keys. The first real run (310 HVAC companies in 12 towns in NJ and NYC) cost $8.91 in Claude and Apify plus 10 Apollo credits, debugging re-runs included. Repeating it is estimated at $6.05 plus 10 credits. Each paid API has a cap in the campaign file, and every paid step prints its planned calls and cost before it spends.'
        },
        {
            icon: QuoteIcon,
            title: 'Does the AI make things up?',
            content:
                'It can try, but it doesn\'t get points for it. Every "yes" needs a word-for-word quote and the URL it came from. Code searches that company\'s own pages and reviews for the quote. If it isn\'t there, the answer becomes "no evidence" and earns nothing. In the first run, 3 of 209 quotes were dropped this way.'
        },
        {
            icon: BookOpenIcon,
            title: 'What\'s a rubric?',
            content:
                'A markdown file of yes/no questions about a company, each with what counts and what doesn\'t ("a contact form is not online booking"). It is sent to Claude word for word. The points for each answer live separately in the campaign YAML, so you tune the ranking by editing numbers, not prompts.'
        },
        {
            icon: ShapesIcon,
            title: 'Can I use it for my niche?',
            content:
                'If your buyers are local or small businesses with a website and Google Maps listing, yes. Copy campaigns/example.yaml and example.rubric.md, set your area, search terms, questions and points, and run --pilot first (about 10 companies; the first pilot cost $0.15). The example campaign is dental practices; the first real one was HVAC.'
        },
        {
            icon: GaugeIcon,
            title: 'How accurate is it?',
            content:
                'Not measured on a holdout yet. On 50 companies labeled by hand (the tuning set, and the labels are not blind), 58% matched the label exactly, and none of the 13 labeled "bad" made the cut. The holdout number will go here when it is measured.'
        }
    ]
    return (
        <div id="faq" className='py-24 sm:py-32'>
            <div className="text-center mb-16">
                <h2 className="text-4xl md:text-5xl font-bold mb-4 text-neutral-800 dark:text-neutral-100">
                    Frequently Asked Questions
                </h2>
                <p className="text-lg md:text-xl text-neutral-600 dark:text-neutral-400 max-w-3xl mx-auto">
                    Cost, trust and fit.
                </p>
            </div>
            <Accordion className='max-w-4xl mx-auto' defaultValue={['item-1']}>
                {items.map((item, index) => (
                    <AccordionItem key={index} value={`item-${index + 1}`}>
                        <AccordionTrigger className='py-4 **:data-[slot=accordion-trigger-icon]:hidden'>
                            <span className='flex items-center gap-4'>
                                <item.icon className='size-4 shrink-0' />
                                <span>{item.title}</span>
                            </span>
                            <PlusIcon className='text-muted-foreground pointer-events-none ml-auto size-4 shrink-0 transition-transform duration-200 group-aria-expanded/accordion-trigger:rotate-45' />
                        </AccordionTrigger>
                        <AccordionContent className='text-muted-foreground'>{item.content}</AccordionContent>
                    </AccordionItem>
                ))}
            </Accordion>
        </div>
    )
}
