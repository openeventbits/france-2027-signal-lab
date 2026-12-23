# Editorial and visual verification

## Editorial lock

The source manuscripts and editorial change record are archived alongside the exact source URL register. The English and French editions use the approved titles, subtitles, seven sections, conclusion and 22 December 2026 research cutoff. Each includes the 84 original links. The new figure markers follow manuscript lines 37, 55, 87, 115 and 145, respectively. No tracking parameters were present in the supplied final manuscripts, and both PDF anchors and Assembly legislature parameters are retained.

The figures are generated from the frozen publication JSON and localized copy. F02 and F05 use publicly reported national vote counts. The original Ipsos 2017, 2022 and December 2026 cross-tabulations were recovered and transcribed in their entirety for the specified respondent groups. See `source-register.md` and `methodology.md` for denominator definitions, the small historical count differences and the distinct meaning of the mathematical overlap bounds.

## Source accessibility

The HTTP source audit records 76 distinct original article and figure URLs, including distinct PDF anchors for the same document. Fifty returned HTTP success and 26 returned other statuses or connection failures. The original links are retained. The academic preview and certain newspaper references are restricted by subscription or automated-access controls; the original Ministry national-result pages were successfully retrieved through web research even though direct requests returned 403. The cited Pouvoirs PDF was recovered directly after a web extraction failure, with the original article reference left intact.

## Publication verification

The publication uses the paired FR27 routes, local Inter font files, native responsive `Plot` primitives, established `analysis-figure` markup, static archive and RSS builders, chart sharing and the existing analysis cover template. The PNGs are captured using the native export pipeline. The ten standalone SVGs contain their own Inter font; the four F04/F05 social-media adaptations share the same data and use landscape 1200 × 675 SVG / 2400 × 1350 PNG canvases. All fourteen SVGs passed Chromium font-loading and text-bound checks. The bilingual OG captures use the repository's existing 1200 × 630 design.

Regression checks in `test_analysis_publication.py` cover the full manuscript paragraphs and links, placement, frozen numerical values, localized cover size, and ten chart PNG/SVG downloads. `tools/responsive-forensics/tests/analysis-sharing.mjs` exercises the two editions at widths 320, 358, 390, 768, 1024 and 1440, including font rendering, SVG bounds, sharing, clipboard fallback, figure downloads, deep-link targeting and language switching. The final execution and deployment status is recorded in the publication implementation record supplied with the archival ZIP.
