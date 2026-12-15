# Independent candidate provider histories

Three parallel artifacts retain provider-native observations:

| Artifact | Identity lock | Recorded unit |
| --- | --- | --- |
| `candidate_polymarket_history.json` | candidate, reviewed market and YES token | implied probability in [0, 1] |
| `candidate_youtube_history.json` | candidate and stable channel ID | API `subscriber_count` |
| `candidate_bluesky_history.json` | candidate and pinned DID | API `followers_count` |

There is no combined social history, ranking, normalization or momentum score.
These measures are not voting intention and are not directly comparable.
Task 5A adds no visible values, movement lines, charts or browser requests.

## Retention, timestamps and identity

Each artifact covers the complete canonical registry, with empty point arrays
for candidates without numeric observations. Identity fields are null only for
unmapped candidates. The envelope's `observed_at` is the source snapshot's real
observation time: it is the history cutoff, not the time the history builder ran.
The retention interval contains that UTC date and the preceding 89 UTC dates.
Only points at or before that exact timestamp are retained, up to 90 points per
candidate. Missing days remain missing, rather than interpolated or filled.

The latest successful observation per candidate/UTC date wins. Equal timestamps
with different values from the same source fail validation. A CLOB/Gamma
price pair at the same timestamp remains separate through source provenance;
the canonical daily point uses the authoritative FR27 snapshot. Ordering is deterministic. Retries with
the same observation are idempotent. An older snapshot cannot roll history back.
History keeps an established identity even while an account is unavailable.
Changing/removing an established mapping fails closed; an explicit reviewed
history migration would be required. A newly reviewed identity may start an
empty previously-unmapped series. New registry candidates start with empty rows;
removing a historical registry ID requires explicit review. Different identities
are never spliced.

## Polymarket: official historical backfill

Requests use the [Polymarket Data API v2](https://docs.polymarket.com/market-data/prices-order-books)
at `GET https://data-api.polymarket.com/v2/prices-history`. The exact reviewed
YES outcome ID is passed as `token_id`. Market and token identity are verified
against the snapshot before collection.

Requests use absolute epoch-second `start` and `end` bounds and daily
`bucket_seconds=86400`. Seven-day request windows are adjacent because start is
inclusive and end is exclusive. Cursor pages retain the same token and bounds.
Returned timestamps, bucket resolutions and probabilities are validated.
Identical samples deduplicate and conflicting prices at the same timestamp fail
validation. Samples outside the retained observation window are discarded.

New provider points use `data_api_v2_prices_history`. Retained observations keep
their original provenance, including `clob_prices_history` and `fr27_snapshot`,
when v2 buckets overlap those dates. Other dates use the latest actual sample
per UTC day. The current FR27 snapshot remains authoritative on its own date.
`latest_source_point` retains the latest raw provider observation for comparison
with the snapshot. Empty responses create no price observations.

`--backfill` requests the bounded initial interval. `--incremental` starts at
the later of the retention boundary and the day before each token's previous
`source_checked_through` date. This small overlap refreshes the previous partial
UTC day. Equal snapshot/watermark timestamps need no new request. A missing
watermark (including a newly reviewed market) needs an initial bounded fetch.
The watermark advances only after every requested window has validated. A
successful empty response still records the checked bound, preventing repeated
full-window downloads. Default mode appends the current snapshot offline.

Requests have a 20-second timeout, at most three attempts, capped Retry-After
delays (30 seconds), a 1 MiB response limit and 10,000-point validation bound.
HTTP 408/425/429 and selected 5xx/network failures retry; malformed data and
other HTTP failures block publication. Diagnostics contain bounded safe status
messages, not raw responses or credentials.

## YouTube: FR27 observations only

There is no official subscriber-count backfill in this method. The first point
is the existing `candidate_youtube.json` observation, not the Task 5A execution
time. Later successful snapshots append through the same daily retention rule.
Hidden subscribers, null counts or unavailable channels never create a numeric
point. An invalid snapshot fails validation instead of being converted to zero.
YouTube rounds subscriber counts down to three significant figures. History
retains exactly those API values; small real changes may remain invisible.
The history builder makes no API call and consumes no additional YouTube quota
or credential. The existing collector alone uses `YOUTUBE_API_KEY`.

## Bluesky: FR27 observations only

There is no follower backfill in this method. History begins with the existing
`candidate_bluesky.json` observation. A changed handle with the same pinned DID
continues the same series. Handles are not series keys. Unavailable or public-web
opt-out snapshots create no numeric point; no follower value is inferred.
Earlier valid observations remain bounded historical evidence, not a claim of
current availability. Any future display must also respect current availability
and opt-out state. The history builder makes no network call and needs no auth.

## Delta helpers, not UI

`derive_delta(row, 7)` and `derive_delta(row, 30)` use the latest retained point
as current. The baseline is the latest retained observation whose **timestamp**
is at or before current minus exactly 7 or 30 days. This is not an array-index
offset, nearest-point interpolation or a claim of an observation on every day.
The helpers return null when no baseline exists, including initial one-point
YouTube/Bluesky histories. Missing history is never zero movement.

Polymarket differences are percentage points (0.459 minus 0.421 returns 3.8),
using decimal arithmetic; counts are signed raw subscriber/follower differences.
There are no relative-growth percentages or normalized deltas. Helpers return
numbers in provider-native units.

## Publication transaction

The existing candidate-family scheduled/manual workflow collects all current
providers, runs offline history tests, updates histories, validates them, then
builds the manifest and candidate family. Provider collection failure skips the
history step and publication. All data validates before an fsync + atomic
replacement per artifact. Any history/network/identity failure leaves its prior
artifact intact and prevents the Git publication transaction. Partial worktree
updates are never published. All three histories are explicitly staged together.

The manifest has independent history lanes, each with its history hash, mapping
and current-snapshot dependency hashes, schema, registry coverage, point count
and actual latest point timestamp. Missing/corrupt/out-of-date histories block
publication. Candidate JSON does not duplicate 90-day raw history. The bounded
artifacts are consumed by the static candidate-page builder; candidate JSON
does not acquire history or derived presentation fields.

## Static card presentation

The separate public-signal cards use the existing provider delta helpers for
seven-day change. Polymarket uses percentage points, YouTube raw subscribers,
and Bluesky raw followers. The authoritative current snapshot remains the
headline and terminal chart observation; validation requires history to contain
that exact timestamp, value and pinned identity. The current CLOB source quote
never replaces the FR27 snapshot. Rendering does not append or rewrite history.

A valid seven-day baseline enables a compact trendline containing only actual
observations from the preceding 30 days, including the current point. No valid
baseline means no movement row, chart or placeholder. A chart also needs at least
seven occupied UTC dates and observations on at least half of the UTC dates
between its first and last visible observations. Sparse windows suppress only
the chart, retaining a valid numeric change. YouTube and Bluesky activate automatically as their histories
accumulate; their initial one-point histories produce no trends.

The inline SVG uses chronological time spacing and a separate local vertical
scale for each provider. Its horizontal extent runs from the earliest visible
observation to the current observation. Counts retain ten-percent vertical padding
inside four-pixel margins. Polymarket uses the larger of that padded range and
**five percentage points** (0.05 in native probability units), shifted within
the native 0–1 bounds; a full-range series cannot extend beyond those bounds.
A 0.05-percentage-point change therefore spans just 0.36 of the 36 vertical SVG
units, rather than filling the plot. All flat series remain centered.

Only observations on the same or consecutive UTC dates, at most 36 hours apart,
can connect. Missing UTC dates always break the line, independent of daily CLOB
sampling jitter around 48 hours. Runs of one or two observations use discrete
dots; only runs of three or more use a line. A small ring marks the authoritative
current snapshot, including when isolated by a gap. No observations are added,
interpolated or moved. The compact chart is left-aligned with the metric and
source link. Missing dates are never filled. Shapes cannot be compared across
platforms. Accessible descriptions name the provider, native unit and seven-day
change. The existing FR27 info controls carry these qualifications. All values
and SVG coordinates are generated at build time, with no browser history/API
requests and no modification to Wikipedia Attention.

PR/general validation runs offline checks only. Live incremental CLOB requests
are restricted to the existing scheduled/manual collection branch. No separate
provider workflows or new secrets were introduced.
