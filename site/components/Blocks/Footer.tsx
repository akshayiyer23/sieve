
import Link from 'next/link';

const linkClass = "text-sm text-gray-600 dark:text-gray-400 hover:text-gray-900 dark:hover:text-white transition-colors"

export const Footer = () => {
    return (
        <footer className="border-t border-gray-200 dark:border-gray-800 mt-24">
            <div className="mx-auto max-w-7xl px-6 py-12">
                <div className="grid grid-cols-1 md:grid-cols-4 gap-8">
                    {/* Brand Section */}
                    <div className="col-span-1 md:col-span-1">
                        <h3 className="text-xl font-bold text-gray-900 dark:text-white mb-4">
                            sieve
                        </h3>
                        <p className="text-sm text-gray-600 dark:text-gray-400">
                            Score every company against your ICP before you pay to enrich it.
                        </p>
                    </div>

                    {/* Project Links */}
                    <div>
                        <h4 className="text-sm font-semibold text-gray-900 dark:text-white mb-4">
                            Project
                        </h4>
                        <ul className="space-y-2">
                            <li><Link href="https://github.com/akshayiyer23/sieve" className={linkClass}>GitHub</Link></li>
                            <li><Link href="https://github.com/akshayiyer23/sieve/blob/main/docs/results.md" className={linkClass}>Results</Link></li>
                            <li><Link href="https://github.com/akshayiyer23/sieve/blob/main/docs/build-log.md" className={linkClass}>Build log</Link></li>
                        </ul>
                    </div>

                    {/* Author Links */}
                    <div>
                        <h4 className="text-sm font-semibold text-gray-900 dark:text-white mb-4">
                            Built by Akshay Iyer
                        </h4>
                        <ul className="space-y-2">
                            <li><Link href="https://github.com/akshayiyer23" className={linkClass}>GitHub</Link></li>
                            <li><Link href="https://linkedin.com/in/akshay-iyer-ab64ba259" className={linkClass}>LinkedIn</Link></li>
                        </ul>
                    </div>

                    {/* Credits */}
                    <div>
                        <h4 className="text-sm font-semibold text-gray-900 dark:text-white mb-4">
                            Credits
                        </h4>
                        <ul className="space-y-2">
                            <li>
                                <Link href="https://github.com/ShadcnDeck/chatdeck-shadcn-saas-landing-page-template" className={linkClass}>
                                    Template: ChatDeck by ShadcnDeck (MIT)
                                </Link>
                            </li>
                        </ul>
                    </div>
                </div>

                {/* Copyright */}
                <div className="mt-12 pt-8 border-t border-gray-200 dark:border-gray-800">
                    <p className="text-sm text-gray-600 dark:text-gray-400 text-center">
                        sieve is MIT licensed.
                    </p>
                </div>
            </div>
        </footer>
    );
};
