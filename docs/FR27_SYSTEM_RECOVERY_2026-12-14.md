# FR27 system recovery, 14 December 2026

## Baseline and evidence

The review branch starts from main commit `184f8ec141cdb19061da85862e0eba7adb4ca34f`. The controlled inputs contained 416 first-round and 147 runoff observations, 64 relevant Commission notices and 30 public citation attestations. The working baseline, saved source responses, PDF text extractions and validation logs are kept in the local recovery evidence directory. The reviewed PDF fixtures and structured admission catalog are checked in so later reviewers can verify the evidence independently.

The December 14 live rehearsal read French Wikipedia revision `242281439`. It produced 426 first-round and 147 runoff observations and 64 relevant notices, with 52 reconciled, three parsed and nine unresolved. The latest fieldwork ended December 11 in both series. All 563 original objects matched their original event IDs, full content, raw source strings and scores. The production polling dataset and Commission registry stay at the baseline in this branch. The rehearsal output is separate from the draft. Sources [French source revision](https://fr.wikipedia.org/w/index.php?oldid=242281439) and [Commission notices](https://www.commission-des-sondages.fr/notices/).

The frozen replay of revision `242202085` produced identical bytes on first generation, a second run from the same inputs and ordinary replay from the admitted corpus. The live run held 376 proposed rows with explicit evidence requirements. Those rows include changed-document cases, unresolved affiliations and unsupported denominators. Coverage and freshness reflect admitted evidence.

## Documentary and numerical decisions

| Notice | Admitted | Existing associations | Disposition |
| --- | ---: | ---: | --- |
| 10414 Harris | 0 | Six first round, two runoff | Keep unresolved. Four additional runoff matchups appear only in the questionnaire. The two published base labels are documented alongside the two sources. |
| 10424 OpinionWay | 0 | 0 | Keep unresolved. The official PDF shows Teddy Riner below 1% on all three published ballots. The Polling Lab links to the documentary results separately. |
| 10430 Elabe | Five first round | Four runoff | Reconcile all nine using the pinned Commission and original Elabe PDFs. Separate adults, registered voters and choices among registered respondents rating their likelihood of voting 8–10 out of 10. |
| 10404 Cluster 17 | One first round | Four first round | Reconcile all five. Use H1's 16 published scores and the published expressed and weighted effective populations. The citation resolver accepts the exact separately pinned H1 successor while requiring every old member. |
| 10362 Harris | 0 | Six first round, two runoff | Reconcile the eight exact ballot/page associations and expose the documented bases. |
| 10382 YouGov | 0 | Five first round, five runoff | Reconcile weighted published ballots. Raw and weighted decided-voter bases remain distinct. |
| 10166A OpinionWay | Four first round | 0 | Reconcile the four exact published March ballots. The source gives registered and certain-to-vote counts. |

The other seven unresolved warnings remain for 10423, 10371, 10333, 10327, 10319, 10264 and 10260. The existing Ifop dash obligation stays open. Exactly seven Commission methods or states change. All other retained coverage decisions and all prior attestation files are preserved.

## Consolidated defect register

| Audit | Status | Root cause, work and verification |
| --- | --- | --- |
| 001 | Public misinformation contained. Replacement evidence pending for 13 raw destinations. | The 30 authenticated replacements remain pinned. Readers no longer receive the 13 destinations verified as broken or unrelated, including archive links to those paths under the alternate HTTP scheme. Retained strings and scores are unchanged. The missing comparable historical digests and conflicting versions remain evidence-limited. |
| 002 | Repaired in prior approved work, verified in recovery. | Scoped French table recognition and historical admission checks preserved. Current-source and frozen transactions succeed. |
| 003 | Numerical gaps repaired where evidence supports admission. | Harris, OpinionWay, Elabe and previously merged Ifop, Ipsos and Odoxa decisions are distinguished above. Questionnaire-only and bounded results retain their documentary limitations. |
| 004 | Repaired. | Cluster 17 H1 independently extracted from the pinned Published column. Its exact successor membership and negative controls retain the 001B protections. |
| 005 | Repaired for reviewed configurations. Remaining bases require sources. | Authenticated population overlays carry scenario-level source pages and preserve historical semantics. Visible FR/EN checks covered Elabe, Harris and OpinionWay, and existing Odoxa histories now survive common JS validation. |
| 006 | Repaired in the projection. | Harris 10362 and YouGov 10382 can reconcile only from the exact retained ballot set and documented source pages. |
| 007 | Repaired. | One Paris reference date per candidate-generation call. Verification reuses the recorded common date or an explicit supplied date, so midnight cannot invalidate an otherwise identical publication. |
| 008 | Repaired in the recovery branch. | Integrates the Elabe obligation repair and independent registry-retention checks. Historical assertions stay pinned while current warnings follow authenticated discoveries and successor decisions. |
| 009 | Infrastructure dependency. | Hosted schedule delivery outside the application remains distinct from code and publication outcomes. The recorded inventory and freshness evidence expose stale sources. Keep measuring scheduled deliveries and design an explicit monitored catch-up policy as a separate operational change. |
| 010 | Repaired across both languages. | The announced dates are distinguished from the future decree convening voters in the homepage, standalone public clocks and their generated headers and HUDs. [Official announcement](https://www.info.gouv.fr/conseil-des-ministres/compte-rendu-du-conseil-des-ministres-du-01-07-2026) and [December decree explanation](https://www.elysee.fr/front/pdf/elysee-module-27851-fr.pdf). |
| 011 | Repaired at the projection boundary. | The observed postcode-and-results-directory template is excluded from public news selection. Historical raw inventory remains available. A genuine editorial headline is the negative control. |
| 012 | Evidence-limited. | Similar titles published on different dates do not establish identical editorial versions. Reconcile publisher article IDs, canonical URLs and publication history before changing cross-transport deduplication. |
| 013 | Repaired for the observed texts. | FR/EN maps recognize both observed publisher values while retaining original source ratings. Focused frontend tests exercise the exact spellings. |
| 014 | Repaired for the reproduced histories. | Daily grid columns can shrink on mobile without widening the document. Chromium validated both languages and widths on agenda and issue histories. |
| 015 | Requires a separate projection migration. | Mobile still receives the full shared wire and some large portraits. Publish a pinned compact homepage wire projection with on-demand source detail and responsive portrait derivatives. Measure transferred bytes, route/render parity and field performance before cutover. |
| 016 | Repaired. | Recovery checks select the production modules, exact review catalog and polling fixtures. CI still uses the actual workflow commands. |
| 017 | Repaired in the workflow. | OG refresh regenerates affected route hashes before checking them and commits required sitemap artifacts. The image capture and publication scheduling are unchanged. |
| 018 | Repaired in the workflow. | The downstream Issues writer validates candidate dossier reproducibility and candidate route evidence after rebase. Candidate-universe publication can update only its two dependent route families. |
| 019 | Repaired on the evidenced controls. | French homepage clock text and Polling Lab reset are localized. English Polling Lab uses the correct search prompt and range legend. |
| 020 | Closed. | The 11 recorded frontend outcomes were reproduced and resolved. The standalone suites now run in hosted PR validation. |
| 021 | Bounded pending parser cleanup. | Poll ingestion and its recovery module checks use pandas 2.3 through 3.x. Explicit table reshaping before pandas 4 remains a parser migration with identical frozen-source acceptance and negative controls. |
| 022 | Requires a separate public taxonomy. | Institute filters still describe source labels in several cases. A reviewed presentation taxonomy can group evidenced labels while retaining the original institute strings, event IDs and package membership. |
| 023 | Repaired in the projection. | March OpinionWay published tables independently read from the exact Commission notice and admitted as four first-round configurations. |

Two other root causes found during recovery were the common candidate polling-history validator rejecting Odoxa's supported respondent population object, and publication writers updating home or candidate content without refreshing route hashes. The core and candidate route records are now synchronized, including the already-authorized Tondelier candidacy transition. The Claims and News writers rebuild and recheck their dependent hashes and sitemaps before and after rebase.

## Staged Commission-first migration

1. Keep Wikipedia as a discovery input with explicit holds. Track per-notice official and pollster-document identities, PDF bytes, page citations, exact ballots, and respondent populations. Record explicitly whether a configuration is numerical, bounded, withheld or questionnaire-only.
2. Write new exact configurations through the existing reviewed admissions and retain immutable audited event IDs. Compare the official output with Wikipedia in a read-only shadow transaction across several waves and source failures. Require agreement on every reviewed score and base, deterministic output, complete retention and preservation of all citation attestations.
3. Once ongoing official discovery covers routine waves, move numerical promotion for those document families behind the authenticated official queue. Leave unreviewed institute identities and ambiguous revisions held. Require side-by-side publication, archive and bilingual browser checks before removing any existing source dependency.
4. Keep publication promotion atomic. Support rollback to the last exact published snapshot and a monitored warning for delayed discovery or suppressed admission. Do not equate discovery time with fieldwork freshness.

## Final release closure

### AUDIT-020 disposition

| Recorded result | Classification and resolution |
| --- | --- |
| Batch A HUD metric key assertion | Stale assertion. Cumulative news, publisher and candidate-watch totals use their three source attributes. The 14-day metric still uses the rolling key. |
| Batch D French runoff minimum-margin caption | Stale assertion. The active individual cards use the localized margin label. Both exact card labels, the common matchup headings and the original data invariants are checked. |
| Batch D English runoff minimum-margin caption | Stale assertion. The English cards use the equivalent margin label and retain the same values, status, fieldwork and evidence. |
| French footer harness error | Test harness defect. The simulated document lacked the element lookup and the cumulative input attributes required by the actual reader code. |
| English footer harness error | Same test harness defect. Both fixtures now supply different cumulative and rolling counts so they detect denominator regressions. |
| Static text localization assertion | Stale assertion. Visible keyed headings and subtitle are checked in their actual semantic HTML positions in both languages. |
| Static aria localization assertion | Production accessibility defect and stale fallback assertion. The race region and generated poll selector have localized names. The test checks all five existing keys and the English fallback names in the English page. |
| Static loading skeleton assertion | Obsolete contract. Published home regions are usable without waiting for hydration. Assert real snapshot evidence and live refresh status on both pages, alongside the existing deferred workspace skeletons. |
| Native explanatory tooltip assertion | Production accessibility defect. Voting dates had native-only titles, and supporting links repeated timestamps in native tooltips. The date is visible with an accessible status, and supporting timestamps are available as text and time elements. |
| HUD publisher explanation assertion | Stale assertion. The focusable tooltip describes the cumulative publisher denominator. |
| Poll comparison workspace assertion | Stale assertion. Issues uses a locale-aware getter. The exclusions for the retired workspace remain strict. |

The standalone suites and release-contract tests run in the hosted dashboard PR gate. The release tests cover every registered French and English clock, all public links and JSON-LD citation metadata, and the separation between raw identity lookup and reader-facing evidence. All 13 audited destinations remain in the historical corpus. The deny rule covers both HTTP schemes, the bare and www Commission hosts, and query or page fragments. No replacement destination was inferred.

### Workflow review

The integrated poll, candidate, news, claims, issue and OG writers share the production queue with cancellation disabled. None of the closure changes alter that queue, scheduling or production job permissions. Search generation still publishes the French and English entrypoints as one staged pair, with rollback if the second replace fails. Candidate-universe route regeneration reads the rebased registry and modifies only the core and candidate route families. News and claims rebuild dependent metadata after rebase and validate before push. Issues checks the candidate dependencies again against the rebased tree. OG checks that the remote base is still the captured base before pushing. Output allowlists, manifest checks, non-forced pushes and the historical transaction’s no-push failure control remain in place. Review of these paths is supported by the executed validation and local offline transaction tests, rather than a production dispatch.

### Campaign Events validation discovered a separate historical regression

During the closure cycle, the triggered Campaign Events gate reproduced two failures from the current Tondelier withdrawal. Main's current-candidacy fallback had removed her candidate association from eight events that still named her as a participant in their source evidence. The party's December 13 announcement and Tondelier's public withdrawal identify the dated transition. The existing lifecycle model now retains her declared eligibility for the eight earlier associations and withdraws it from the end of the confirmed Paris date. The full timestamp uses a date boundary, not a claim about the minute of the announcement. All 346 campaign event IDs, source references, dates, and other candidate associations remain unchanged. [Les Écologistes’ announcement](https://www.lesecologistes.fr/posts/548xK1CZVif6lgjPDXeTBP/les-ecologistes-approuvent-l-accord-de-coalition-avec-la-france-insoumise) and [Tondelier’s statement](https://www.lemonde.fr/politique/video/2026/12/13/presidentielle-2027-marine-tondelier-annonce-le-retrait-de-sa-candidature_6821372_823448.html).

### Accepted maintenance backlog

1. Authenticate replacements for the suppressed historical URLs when comparable original evidence becomes available.
2. Preserve the separate documentary obligations for unpublished, bounded or otherwise unauthenticated polling configurations.
3. Reduce mobile transfer size with compact initial projections and responsive image variants.
4. Implement Commission-first ingestion through the documented shadow and cutover stages.
5. Migrate ragged-table parsing before adopting pandas 4.
6. Develop a reviewed public institute taxonomy that preserves original identity and package membership.
7. Monitor hosted schedule delivery.
8. Resolve cross-transport duplicates only after verifying canonical publisher identities and editorial versions.
