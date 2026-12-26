# Polling ingestion diagnostics

From the repository root, compare live French Wikipedia with the source revision recorded in the published runoff archive.

    python -B diagnose_polls.py

Replay a specific change using the same historical-retention mode as the scheduled ingestion.

    python -B diagnose_polls.py --compare-to 242626625 --revision 242683176

Use captured MediaWiki JSON responses or the compressed regression fixtures for an offline replay. The first-round, runoff and Commission inputs default to the tracked snapshots. Supply alternate inputs with `--first-round`, `--second-round` and `--commission-registry`.

    python -B diagnose_polls.py --baseline-fixture test_fixtures/fr27_polling/fr_mediawiki_242626625.json.gz --source-fixture test_fixtures/fr27_polling/fr_mediawiki_242685876.json.gz

Add `--check-official` to refresh the Commission index, compare notice fingerprints, citations and metadata, and include live official-parser ballots in reconciliation. This option can take several minutes. The default uses the retained Commission registry to verify known aliases. Both modes report to standard output and exit with code 2 if a source or reconciliation stage fails. The website build and publication are separate from the diagnostic.

A discrepancy includes its previous and incoming values when a unique comparison exists. An ambiguous pairing is reported as separate incoming and missing ballots. Review the official ballot and respondent-base pages before authorizing a factual correction. A verified citation or commissioner label can retain an existing exact observation. The reviewed notice, its official fingerprint, the wave, ballot and sample must agree.

The Update polls workflow captures the Wikipedia response it used. A fetch failure adds a comparison to the run summary and attaches the complete JSON report.

## December 25, 2026 incident

Revision 242683176 corrected two Harris runoff attributions to M6, RTL and L’Express and changed six May runoff citations from the pollster report to Commission notice 10192. The observed revision 242685876 produced the same polling records. None of the 391 first-round or 160 runoff source records changed fieldwork dates, sample counts, candidates or scores. Changes to styling, footnotes and table annotations left the accepted and rejected row counts intact.

Notice 10393’s p. 3 identifies all three commissioners. Its p. 50 authenticates the 1,208-respondent matchup and Mélenchon 35% / Le Pen 65%. Notice 10414’s cover and methodology confirm the same three commissioners for the December wave. Notice 10192 records M6 and RTL and the May survey. The historical published citations remain attached to the existing events.

- [Notice 10393](https://www.commission-des-sondages.fr/files/notices/2026/novembre/10393-pres-iv-vague-10-toluna-harris-interactive-23-novembre.pdf)
- [Notice 10414](https://www.commission-des-sondages.fr/files/notices/2026/decembre/10414-pres-iv-toluna-harris-interactive-rtl-6-decembre.pdf)
- [Notice 10192](https://www.commission-des-sondages.fr/files/notices/2026/mai/10192-pres-toluna-harris-interactive-29-mai.pdf)

The Commission refresh also found two round-classification differences with identical PDF fingerprints. Notice 10178 remains excluded as a political opinion survey. Its registry round hint normalized during the first local replay. The source classifier flagged both rounds for notice 10415. The existing Ipsos review retained only the authenticated first-round findings.
