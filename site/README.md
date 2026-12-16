# sieve site

The landing page for [sieve](https://github.com/akshayiyer23/sieve). Next.js, Tailwind CSS and
shadcn/ui, built on the [ChatDeck](https://github.com/ShadcnDeck/chatdeck-shadcn-saas-landing-page-template)
template by ShadcnDeck (MIT, see [LICENSE](LICENSE)). The design, components and animations are
the template's; only the content changed.

Every number on the page comes from [docs/results.md](../docs/results.md). In "What sieve
found", website quotes are word for word from the first run (each passed the quote check), and
review evidence is a short paraphrase, never the review's text. Company and person names are
left out.

```bash
corepack pnpm install
corepack pnpm dev      # http://localhost:3000
corepack pnpm build
```

To add the demo video, set `LOOM_EMBED_URL` in `components/Blocks/Hero.tsx`.
