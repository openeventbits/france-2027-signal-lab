# Analysis publications

FR27 builds the English archive at `/en/analysis/` and the French archive at
`/analyses/`. Each publication has a shared ID and a separate slug and
metadata for each edition. The archive lists dated entries newest first.

1. Add the publication to `content/analysis/publications.json`. Supply both edition
   titles and subtitles. Set `published_on` to the approved release date and
   `research_cutoff` to the evidence cutoff. Use `null` for a publication date or
   author that still needs editorial confirmation.
2. Put each approved body in its publication directory as `en.html` or
   `fr.html`. Use paragraphs, second-level section headings and inline source
   links. The builder reads these as trusted editorial HTML fragments. The page
   template supplies the title, subtitle, language links, footer and metadata.
3. For figures, set `figures` to `true`, supply `data.json` and both
   `figures.<language>.json` files, and place a `<!-- figure:group-id -->`
   marker in each body. The shared data declares the figure groups, series and
   source URLs. The localized files supply titles, labels and methodological
   notes. Keep the same data for both editions and freeze it at the cutoff.
   The included renderers support horizontal bars and a two-series time chart.
4. Build the static pages, route registry and sitemaps. Pass the actual build
   date to the route registry as its effective modification date.

```powershell
python build_analysis_pages.py
python build_route_registry.py --effective-date YYYY-MM-DD
python build_sitemaps.py
python -m unittest test_analysis_publication test_fr27_section_launcher
python -m http.server 8766 --bind 127.0.0.1
```

The FR27 masthead disclosure reads its Analysis destination from the shared
launcher registry. Run `python fr27_section_launcher.py --all-pages` if that
registry changes and the already-rendered family pages need to be refreshed.

