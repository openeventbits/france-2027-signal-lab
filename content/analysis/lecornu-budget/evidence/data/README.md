# Publication-specific evidence snapshot

The CSVs are fixed as of **22 December 2026**. They can be read with Excel or any UTF-8 CSV reader. [Source register](../evidence/source-register.md)

| File | Contents and method |
| --- | --- |
| `assembly-8738-for.csv` | The Assembly’s 116 nominal affirmative votes for deletion of Article 3 on 15 October, with stable deputy IDs, official group at the vote and profile URL. |
| `assembly-10424-for.csv` | The Assembly’s 166 nominal affirmative votes for the Vallaud censure motion on 14 December, with the same fields. |
| `F01-deputy-cross-match.csv` | Left join from the October affirmative roll to the December affirmative roll by `deputy_id`. Missing matches are labelled as no recorded vote for the motion. The December column for group is left blank where there is no affirmative record. |
| `F01-summary.csv` | Four October cohorts and counts. Other left groups are SOC, Écologiste et Social and GDR. Other groups are Droite Républicaine, LIOT and UDR. |
| `censure-counterfactuals.csv` | Vallaud motions on the state budget. Calculations add all RN votes or all RN and UDR votes to the actual count, keeping every other deputy’s vote fixed. |
| `december-budget-censure-votes.csv` | Fixed roll-call links and totals for all 14 motions, and recorded affirmative votes from RN and UDR. |
| `F02-fiscal-effects.csv` | Report 282 columns A and D in billions of euros. Totals sum the two plotted effects for each scenario. |
| `F03-tax-allowance.csv` | Ceiling values, scope, status and eligibility rules by legislative stage. Blank numeric fields indicate provisions without an independent euro ceiling. |
| `F04-calendar.csv` | Dated milestones and expected windows, with legal and administrative status and source IDs. Timeline spacing is schematic. |

The article-specific evidence consists of these tables, the dated source register, the checked readings in the verification report and the input fingerprints. It can be reviewed independently of later changes to FR27.
