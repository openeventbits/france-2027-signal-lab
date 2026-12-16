# How Far Can David Lisnard Go?

Evidence was frozen on 16 December 2026. The two editions use the same numbers. The analysis renderer reads only this publication’s inputs for the figures. The reference numbers below are keys in [evidence.json](evidence.json), which records fieldwork, bases, questions, original URLs, physical PDF pages and PDF checksums.

## Verification

- OpinionWay for CNEWS (1, 12, 0). The September and November ballots on page 14 match in all 13 names. Lisnard gained eight points and Philippe, Attal and Retailleau moved from 29 to 21 together. Both totals are 31. In December, de Villepin and Riner replaced Tondelier and Bouamrane. The snapshots do not track individuals.
- Harris (2, 3). The 14-name ballots including Tondelier put Lisnard at 11 then 16 and the other three at 17 then 15 combined. The question about the expected winner and the “beaucoup” response on qualification use registered respondents. Neither is electoral potential.
- Ipsos BVA (4). Pages 49–57 distinguish the panel of 9,916 from the 9,376 expressed intentions on the December ballot. Lisnard was absent in September. The six earlier preferences on page 53 account for 11 points and increased certainty of voting for 2.5. The September scores of Philippe and Retailleau were 14 and 7. Page 76 gives 65 and 37 in the central bloc.
- Odoxa (5, 19). The two questions use the same centrist definition. The lower bound is 20% from the published margins and 19% allowing for whole-point rounding. Neither is a measured joint distribution. Both editions use the approved qualification.
- Ifop (20, 17, 7, 18). Declared certainty rose from 44% to 53% on the four-contender ballots. The 90% retention exercise holds the number of valid votes fixed. It yields a gain of 1.95 points in November and zero in December.
- Ipsos (4, pages 28 and 31). The four candidates sum to 27%. For each recalled electorate the scenario multiplies the printed Lisnard share by 25/13.5. This keeps that group’s relative weight among his supporters if its share of valid intentions stays fixed. Entries below 1% remain open bounds in sums of published entries. The original rounding and sampling uncertainty remain. No transfer rate or forecast is implied.
- Ipsos (4, pages 35, 39, 52 and 54). The two lists swap Philippe for Attal. Within Macron’s recalled electorate Lisnard goes from 26 to 31 and Glucksmann from 19 to 22. These contrasts are distinct from the panel contributions. Ifop (8, 7) shows the same eight candidates and the same two-point Lisnard lead, with both men and Glucksmann up a point.
- The 14 December account of Attal’s remarks (6) quotes the interview. The 13 December announcement (16) supports the stated electoral motivation and confirms the agreement reported in L’Humanité (9).
- Six paired runoffs are listed in evidence.json. For Cluster17 use Dormagen’s account (24, section 9). The notice (15) covers only round one. The later OpinionWay result uses 517 expressed choices (0, page 15). Harris (3, pages 62–64) reports a single non-choice category within each first-round group. The 50–50 split uses only expressed choices.

## Reproduction

Run `python analysis_electorate.py` and `node .github/scripts/export-electorate.cjs` at the repository root using the existing Playwright cover environment. The two render sizes use the same values and scales. The earlier analysis assigns cyan to Lisnard and violet to Philippe. Other preferences use neutral marks. Stripes denote changes in participation or non-choice, and hollow diamonds denote calculated thresholds.

Follow [the analysis build instructions](../../../docs/analysis-publications.md) for the pages, covers, registry and sitemaps. Run `python -m unittest test_analysis_electorate test_analysis_publication test_fr27_section_launcher test_route_registry`. The prose hashes use all 41 substantive blocks per language, counting the title, subtitle and cutoff, with the authorized change to the Odoxa sentence. The English exhibit and its note are preserved in the expandable data, with French equivalents.

Both editions were checked at 320, 390, 540, 768 and 1440 pixels. Checks covered all three placements, text and link targets, table access, document width, chart labels, language switching, localized sharing, clipboard fallback and separate 1200 × 630 covers.
