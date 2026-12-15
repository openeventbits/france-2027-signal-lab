# Analysis publications

FR27 builds English analyses under `/en/analysis/` and French analyses under
`/analyses/`. A stable ID pairs the two editions while each edition owns its
slug and metadata. The archive lists dated publications newest first.

1. Add a record to `content/analysis/publications.json`. Supply the title and
   subtitle from each approved document, the actual publication date in
   `published_on`, and the separate evidence cutoff in `research_cutoff`.
   Keep the publication date fixed once released. Use `null` if there is no
   approved byline or the release date has yet to be set.
2. Save the approved editions as `en.html` and `fr.html` in their shared
   publication directory. Use paragraphs, second-level headings and inline
   source links. The builder reads these as trusted editorial HTML fragments.
   It adds the shared layout, language switch, archive link and share controls.
   X, LinkedIn, email and copy link use the localized article title and canonical
   URL where each service supports them. Clipboard failure exposes the URL for
   manual copying.
3. For figures, set `figures` to `true` and supply `data.json` with the
   verified numeric data, direct source URLs and one figure per insertion
   marker. Use `<!-- figure:group-id -->` immediately after the relevant
   paragraph. Supply localized titles, descriptions and study notes in
   `figures.en.json` and `figures.fr.json`. Freeze the shared numeric data
   at the evidence cutoff. The page renders each figure in the reading column.
4. Set each edition's `cover.path` to a dedicated PNG under
   `/assets/analysis/<publication-id>/` and supply localized `cover.alt`.
   Capture it from the built edition with the existing Playwright OG script
   in Analysis mode. The same script uses the FR27 masthead and the article's
   actual title to export a 1200 × 630 image. Inspect both exports and include
   them with the generated pages. Article metadata derives the absolute cover
   and canonical URLs from the production origin. The scheduled generic cover
   refresh serves the rest of FR27.

Build and preview from the repository root.

```powershell
python build_analysis_pages.py
python build_route_registry.py --effective-date YYYY-MM-DD
python build_sitemaps.py
python -m http.server 8766 --bind 127.0.0.1
```

With the preview running and the repository's Playwright Chromium available,
capture each edition by changing the route and output pathname. The capture
script resolves Playwright through Node's normal module lookup. Set
`NODE_PATH` to the installed tooling directory's `node_modules` if needed.

```powershell
$env:FR27_OG_KIND = 'analysis'
$env:FR27_OG_URL = 'http://127.0.0.1:8766/en/analysis/<slug>/'
$env:FR27_OG_OUTPUT = 'assets/analysis/<publication-id>/en.png'
node .github/scripts/capture-og-cover.cjs
```

Repeat with the French article under `/analyses/<slug>/` and a French PNG.
Run `python -m unittest test_analysis_publication test_fr27_section_launcher`
after rendering. If the shared launcher registry changes,
`python fr27_section_launcher.py --all-pages` refreshes its already-rendered
family pages.
