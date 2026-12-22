"""Authenticated study identity, immutable observations, URLs and homepage eligibility parity."""
import calendar
import copy
import gzip
import hashlib
from datetime import date
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import unicodedata
from unittest.mock import patch

import build_candidate_signals as signals
import build_poll_explorer as explorer
import build_poll_pages as pages
import poll_studies as studies
import poll_contract as contract
from fetch_polls import integrate_french_migration_source

ROOT = Path(__file__).resolve().parent


def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def run_node(script, value=None):
    result = subprocess.run(["node", "-e", script], cwd=ROOT,
                            input=json.dumps(value), capture_output=True,
                            text=True, encoding="utf-8", check=True)
    return json.loads(result.stdout)


HOMEPAGE_SCRIPT = r'''
const fs = require("fs"), vm = require("vm");
const input = JSON.parse(fs.readFileSync(0,"utf8"));
const source = fs.readFileSync(input.page,"utf8").replace(/\r\n/g,"\n");
const context = {polls:input.polls, result:null};
vm.createContext(context);
vm.runInContext(fs.readFileSync("assets/poll-study-bindings.js","utf8"),context);
let functions = "const raceGlanceState={selectedHypothesisByPoll:{}};\n";
for(const name of ["candidateScore","isValidFirstRoundPollEvent","normalizeComparableText",
  "subtractCalendarMonths","deriveLatestFieldworkSummary","derivePollCoverage","formatComparableDelta","formatComparableChange",
  "deriveComparableChange","raceCandidateField","raceCandidateFieldDistance","raceCandidateFieldChanges",
  "deriveRacePreviousPollDifference","racePollEventKey","buildRacePollPackages","raceComparableCandidateCount","rankRacePollPackages"]){
 const start=source.indexOf("    function "+name+"(");
 if(start<0)throw Error(name);
 const end=source.indexOf("\n    }",start)+6;
 functions+=source.slice(start,end)+"\n";
}
vm.runInContext(functions+`
const valid=polls.filter(isValidFirstRoundPollEvent);
const packages=rankRacePollPackages(buildRacePollPackages(valid),valid);
result={valid_ids:valid.map(e=>e.event_id),latest:deriveLatestFieldworkSummary(valid),coverage:derivePollCoverage(valid),packages:packages.map(p=>({
 key:p.key,pollster:p.pollster,ids:p.events.map(e=>e.event_id),
 selected:p.events[raceGlanceState.selectedHypothesisByPoll[p.key]].event_id,
 counts:p.events.map(e=>raceComparableCandidateCount(e,valid))})),
 comparisons:polls.filter(e=>FR27PollStudies.member(e)).map(e=>({id:e.event_id,
 strict:deriveComparableChange(valid,"Marine Le Pen",e.fieldwork_end,e),
 formatted:formatComparableChange(deriveComparableChange(valid,"Marine Le Pen",e.fieldwork_end,e)),
 previous:deriveRacePreviousPollDifference(valid,"Marine Le Pen",e)}))};
`,context);
process.stdout.write(JSON.stringify(context.result));
'''


NOTICE_10393_LABEL_SCRIPT = r'''
const fs = require("fs"), vm = require("vm");
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const source = fs.readFileSync(input.page, "utf8").replace(/\r\n/g, "\n");
const start = source.indexOf("    function racePollSampleText(");
if (start < 0) throw Error("Missing race poll sample label");
const end = source.indexOf("\n    }", start) + 6;
const context = {
  document: {documentElement: {lang: input.language}},
  events: input.events, racePollNumber: String,
  translate: (_, fallback, args = {}) => fallback.replace("{sample}", args.sample),
};
vm.createContext(context);
const result = vm.runInContext(source.slice(start, end) + "\nevents.map(racePollSampleText)", context);
console.log(JSON.stringify(result));
'''


VALIDATOR_SCRIPT = r'''
const fs=require("fs"), vm=require("vm");
const input=JSON.parse(fs.readFileSync(0,"utf8"));
const source=fs.readFileSync(input.page,"utf8").replace(/\r\n/g,"\n");
const start=source.indexOf("    function isValidFirstRoundPollEvent(");
if(start<0)throw Error("Missing homepage validator");
const end=source.indexOf("\n    }",start)+6;
const context={events:input.events,result:null};
vm.createContext(context);
vm.runInContext(source.slice(start,end)+`
if (${Boolean(input.nonfinite)}) {
  const base=events[0];
  const partial={...base,reported_total:98,completeness_status:"partial",partial_scenario:true,
    unreported_share:2,candidates:[{...base.candidates[0],score:50},{...base.candidates[1],score:48}]};
  events=[NaN,Infinity,-Infinity].flatMap(value=>[
    {...base,reported_total:value},
    {...base,candidates:[{...base.candidates[0],score:value},...base.candidates.slice(1)]},
    {...partial,unreported_share:value}
  ]);
}
result=events.map(isValidFirstRoundPollEvent);
`,context);
console.log(JSON.stringify(context.result));
'''


def python_accepts(event):
    try:
        contract.validate_poll_event(event)
    except contract.PollContractError:
        return False
    return True


class HomepageEligibilityTests(unittest.TestCase):
    @staticmethod
    def event(total=100, partial=False):
        event = {
            "round": "first_round", "pollster": "Test institute",
            "fieldwork_start": "2026-09-01", "fieldwork_end": "2026-09-02",
            "hypothesis": "Test scenario", "source_url": "https://example.test/poll",
            "candidates": [{"name": "Candidate A", "score": 50},
                           {"name": "Candidate B", "score": total - 50}],
            "reported_total": total, "completeness_status": "partial" if partial else "complete",
            "partial_scenario": partial, "unreported_share": 100 - total if partial else None,
        }
        event["scenario_key"] = contract.make_scenario_key(c["name"] for c in event["candidates"])
        event["event_id"] = contract.make_event_id(event["pollster"], event["fieldwork_start"],
                                                  event["fieldwork_end"], event["hypothesis"], event["source_url"])
        return event

    def assert_parity(self, cases, expected):
        self.assertEqual([python_accepts(event) for event in cases], expected)
        for page in ("index.html", "en/index.html"):
            with self.subTest(page=page):
                self.assertEqual(run_node(VALIDATOR_SCRIPT, {"page": page, "events": cases}), expected)

    def test_complete_total_boundaries_match_python(self):
        totals = [99, 100, 101, 102, 102.000001, 103, 98.999999, 98]
        self.assert_parity([self.event(total) for total in totals], [True] * 4 + [False] * 4)

    def test_partial_scenarios_and_completeness_flags_match_python(self):
        complete, partial = self.event(), self.event(98, partial=True)
        cases = [partial, self.event(50, partial=True),
                 dict(complete, partial_scenario=True), dict(complete, partial_scenario=0),
                 dict(complete, completeness_status="partial"), dict(complete, unreported_share=0),
                 dict(partial, partial_scenario=False), dict(partial, partial_scenario=1),
                 dict(partial, completeness_status="complete"), dict(partial, unreported_share=None),
                 dict(partial, unreported_share=3), dict(partial, reported_total=97),
                 self.event(99, partial=True), self.event(102, partial=True),
                 dict(complete, completeness_status="unknown"), dict(complete, reported_total=101)]
        self.assert_parity(cases, [True, True] + [False] * (len(cases) - 2))

    def test_malformed_events_and_candidates_remain_rejected(self):
        event = self.event()
        cases = [None, {}, [], "invalid", dict(event, round="second_round"),
                 dict(event, event_id=None), dict(event, scenario_key=None),
                 dict(event, candidates=None), dict(event, candidates=[]),
                 dict(event, candidates=event["candidates"][:1]), dict(event, reported_total="100")]
        for candidate in [None, {}, {"name": "", "score": 50}, {"name": " ", "score": 50},
                          {"name": 1, "score": 50}, {"name": "Candidate B", "score": 50},
                          {"name": "Candidate A", "score": -1}, {"name": "Candidate A", "score": "50"},
                          {"name": "Candidate A", "score": True}, {"name": "Candidate A", "score": None}]:
            cases.append(dict(event, candidates=[candidate, event["candidates"][1]]))
        self.assert_parity(cases, [False] * len(cases))

    def test_non_finite_numbers_remain_rejected(self):
        event = self.event()
        for number in (float("nan"), float("inf"), float("-inf")):
            self.assertFalse(python_accepts(dict(event, reported_total=number)))
            changed = copy.deepcopy(event)
            changed["candidates"][0]["score"] = number
            self.assertFalse(python_accepts(changed))
            self.assertFalse(python_accepts(dict(self.event(98, partial=True), unreported_share=number)))
        for page in ("index.html", "en/index.html"):
            with self.subTest(page=page):
                self.assertEqual(run_node(VALIDATOR_SCRIPT, {"page": page, "events": [event], "nonfinite": True}),
                                 [False] * 9)


class Notice10393ProjectionTests(unittest.TestCase):
    wave_id = "wave-8606000072305c91"
    ballot_bases = {
        "badbcb42e0e79cfacfcb39ac14f8d084540abf34abe74f932744d3be4866155d": 1460,
        "007588b15ef5486623be7fc5de44fb458dc702a1fd1a7f7e962dcb6df7eb06cf": 1451,
        "bac6133679c73707e3b24272c5c3d2ae008cea293c1cd6d37e0b17e1bcdd078b": 1453,
    }

    @classmethod
    def setUpClass(cls):
        # Replay the November source against its frozen pre-correction corpus.
        # Pairing it with live December inputs trips the production drift guard.
        fixtures = ROOT / "test_fixtures/fr27_polling"
        baseline = gzip.decompress((fixtures / "notice_10400_previous_387_123.json.gz").read_bytes())
        if hashlib.sha256(baseline).hexdigest() != (
            "71f9ef2046eabc889b18ac49efd41a4e72357e7d5d30e6f4cfbff73d39dc05c6"
        ):
            raise AssertionError("Notice 10393 replay baseline changed")
        prior = json.loads(baseline)
        cls.before = prior["first_round"]
        previous_second = prior["second_round"]
        fixture = fixtures / "fr_mediawiki_241955474.json.gz"
        parsed = json.loads(gzip.decompress(fixture.read_bytes()))["parse"]
        corrected, second, _, _ = integrate_french_migration_source(
            parsed, cls.before, previous_second, [], retain_published_history=True,
        )
        cls.corrected = {event["event_id"]: event for event in corrected}
        cls.after = [
            cls.corrected[event["event_id"]] if event["event_id"] in cls.ballot_bases else event
            for event in cls.before
        ]
        cls.previous_second = previous_second
        cls.corrected_second = second
        cls.explorer_before = explorer.build_poll_explorer(cls.before)
        cls.explorer_after = explorer.build_poll_explorer(cls.after)
        cls.wave = next(w for w in cls.explorer_after["waves"] if w["wave_id"] == cls.wave_id)

    def test_live_data_retains_reviewed_bases(self):
        current = {row["event_id"]: row for row in read("polls.json")}
        for key, count in self.ballot_bases.items():
            self.assertEqual(current[key]["respondent_bases"]["expressed_certain_voters"], count)
            self.assertEqual(current[key]["sample_size"], 2088)
            self.assertEqual(current[key]["sample_scope"], "registered_voters")
        runoff = {row["event_id"]: row for row in read("second_round_polls.json")["events"]}
        row = runoff["c1b6ce406113413245d224cb33b1ac325866955400f5044511912ceb2936aceb"]
        self.assertEqual((row["sample_size"], row["sample_scope"]), (1208, "matchup_respondents"))

    def test_reviewed_ballots_preserve_wave_routes_and_candidate_history(self):
        by_id = {wave["wave_id"]: wave for wave in self.explorer_before["waves"]}
        after = {wave["wave_id"]: wave for wave in self.explorer_after["waves"]}
        self.assertEqual(by_id.keys(), after.keys())
        self.assertEqual(
            {key: wave for key, wave in by_id.items() if key != self.wave_id},
            {key: wave for key, wave in after.items() if key != self.wave_id},
        )
        self.assertEqual(self.wave["page_path_fr"], by_id[self.wave_id]["page_path_fr"])
        self.assertEqual(self.wave["page_path_en"], by_id[self.wave_id]["page_path_en"])
        self.assertEqual((self.wave["sample_size"], self.wave["sample_scope"], self.wave["scenario_count"]),
                         (2088, "registered_voters", 3))
        self.assertEqual(
            {row["event_id"]: row["respondent_bases"]["expressed_certain_voters"]
             for row in self.wave["scenarios"]},
            self.ballot_bases,
        )
        for event in self.before:
            if event["event_id"] in self.ballot_bases:
                self.assertEqual(self.corrected[event["event_id"]], {
                    **event, "sample_scope": "registered_voters",
                    "respondent_bases": {"expressed_certain_voters": self.ballot_bases[event["event_id"]]},
                })
        runoff_id = "c1b6ce406113413245d224cb33b1ac325866955400f5044511912ceb2936aceb"
        old = next(row for row in self.previous_second if row["event_id"] == runoff_id)
        self.assertEqual(next(row for row in self.corrected_second if row["event_id"] == runoff_id),
                         {**old, "sample_size": 1208, "sample_scope": "matchup_respondents"})
        candidates = [{"candidate_id": "marine-le-pen", "candidate_name": "Marine Le Pen"}]
        history = signals.project_candidate_poll_history(candidates, self.after)
        rows = [row for row in history["marine-le-pen"]["observations"]
                if row["pollster"] == "Harris" and row["fieldwork_end"] == "2026-11-19"]
        self.assertEqual([(r["sample_size"], r["hypothesis_count"], r["range_min"], r["range_max"])
                          for r in rows], [(2088, 3, 30, 31)])

    def test_bilingual_homepages_match_python_grouping_and_label_the_ballot_base(self):
        event = next(event for event in self.after if event["event_id"] in self.ballot_bases)
        python_groups = {p["package_key"]: [e["event_id"] for e in p["events"]]
                         for p in signals.build_poll_packages(self.after)}
        for page, language, survey_label, ballot_label in (
            ("index.html", "fr", "inscrits", "votes exprimés pour ce scénario"),
            ("en/index.html", "en", "registered voters", "expressed votes for this ballot"),
        ):
            with self.subTest(page=page):
                result = run_node(HOMEPAGE_SCRIPT, {"page": page, "polls": self.after})
                self.assertEqual({p["key"]: p["ids"] for p in result["packages"]}, python_groups)
                labels = run_node(NOTICE_10393_LABEL_SCRIPT, {
                    "page": page, "language": language,
                    "events": [event, {**event, "respondent_bases": None}],
                })
                self.assertEqual(labels, [
                    f"2088 {survey_label} · {self.ballot_bases[event['event_id']]} {ballot_label}",
                    "Sample 2088",
                ])

    def test_bilingual_poll_pages_show_survey_and_ballot_bases(self):
        from lxml import html

        shells = pages.load_shell_templates(ROOT)
        for language, sample_label, ballot_label in (
            ("fr", "ÉCHANTILLON · INSCRITS", "BASE DU SCÉNARIO · VOTES EXPRIMÉS"),
            ("en", "SAMPLE · REGISTERED VOTERS", "BALLOT BASE · EXPRESSED VOTES"),
        ):
            with self.subTest(language=language):
                shell = shells[language]
                rendered = pages.render_page(
                    self.wave, language=language, wave_count=len(self.explorer_after["waves"]),
                    header=shell["header"], footer=shell["footer"], favicon="",
                    og_image_url="", related_waves=[],
                )
                doc = html.fromstring(rendered.decode("utf-8"))
                self.assertIn(sample_label, doc.text_content())
                for index, scenario in enumerate(self.wave["scenarios"], 1):
                    detail, = doc.xpath(f'//details[@id="scenario-{index}"]')
                    count = pages.format_integer(self.ballot_bases[scenario["event_id"]], language)
                    self.assertIn(f"{ballot_label} {count}", detail.text_content())


class ReviewedStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.polls = read("polls.json")
        cls.binding = studies.load_binding()
        cls.ids = [m["event_id"] for m in cls.binding["members"]]
        cls.h2, cls.h1, cls.h3 = cls.ids
        cls.payload = explorer.build_poll_explorer(cls.polls)
        cls.wave = next(w for w in cls.payload["waves"] if w["wave_id"] == cls.binding["canonical_wave_id"])

    def test_exact_document_and_complete_event_pins(self):
        self.assertEqual(self.binding["source_document"]["sha256"],
                         "f97e63a028f809d62db0d961a4a271ef38581dac2fda6c58ec36f8be35ac8448")
        self.assertEqual([m["pdf_page"] for m in self.binding["members"]], [9, 5, 13])
        self.assertEqual(studies.object_digest(self.binding), studies.BINDING_SHA256)
        for event in self.polls:
            if event["event_id"] in self.ids:
                self.assertEqual(studies.object_digest(event), studies.reviewed_member(event)["object_sha256"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "changed.json"
            changed = copy.deepcopy(self.binding)
            changed["canonical_pollster"] = "Other"
            path.write_text(json.dumps(changed), encoding="utf-8")
            with self.assertRaises(ValueError):
                studies.load_binding(path)
            with self.assertRaises(ValueError):
                studies.authenticate_document(path)

    def test_any_event_fact_drift_missing_member_duplicate_or_extra_member_fails_closed(self):
        event = next(e for e in self.polls if e["event_id"] == self.h1)
        for field, value in [("pollster", "Cluster17"), ("source_url", "https://example.test/"),
                             ("commissioner", "Politico"), ("unrelated_extra_field", True)]:
            changed = copy.deepcopy(event)
            changed[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                studies.reviewed_member(changed)
        changed = copy.deepcopy(event)
        changed["candidates"][0]["score"] = 0
        with self.assertRaises(ValueError):
            studies.reviewed_member(changed)
        for values in [[e for e in self.polls if e["event_id"] != self.h1], self.polls + [event]]:
            with self.assertRaises(ValueError):
                studies.validate_study_membership(values)
        extra = copy.deepcopy(event)
        extra.update(event_id="new-unreviewed", pollster="Cluster17")
        with self.assertRaises(ValueError):
            studies.validate_study_membership(self.polls + [extra])
        unknown = dict(event, event_id="unreviewed")
        self.assertEqual(studies.projected_pollster(unknown), "Cluster 17")

    def assert_reviewed_census(self, polls, payload):
        raw_wave_keys = {
            (event["pollster"], event["fieldwork_start"], event["fieldwork_end"], event.get("sample_size"))
            for event in polls
        }
        unbound_labels = {
            event["pollster"] for event in polls if event["event_id"] not in self.ids
        }
        expected_labels = unbound_labels | {self.binding["canonical_pollster"]}
        projected_labels = {institute["name"] for institute in payload["institutes"]}
        self.assertEqual(payload["metrics"]["wave_count"], len(raw_wave_keys) - 1)
        self.assertEqual(payload["metrics"]["institute_count"], len(expected_labels))
        self.assertEqual(payload["metrics"]["scenario_count"], len(polls))
        self.assertEqual(projected_labels, expected_labels)
        self.assertEqual("Cluster 17" in projected_labels, "Cluster 17" in unbound_labels)

    def test_single_reviewed_merge_reduces_wave_census_and_preserves_unbound_labels(self):
        self.assert_reviewed_census(self.polls, self.payload)
        self.assertEqual([s["event_id"] for s in self.wave["scenarios"]], self.ids)
        self.assertEqual(self.wave["selected_event_id"], self.h2)
        self.assertEqual(self.wave["source_pollster_labels"], ["Cluster 17", "Cluster17"])
        self.assertEqual(sum(w["fieldwork_end"] == "2026-10-22" and w["pollster"] == "Cluster17" for w in self.payload["waves"]), 1)

    def test_institute_census_with_and_without_an_unbound_cluster_label(self):
        fixture = ROOT / "test_fixtures/fr27_polling/cluster17_10339_published_349_108.json.gz"
        historical = json.loads(gzip.decompress(fixture.read_bytes()))["first_round"]
        unbound = HomepageEligibilityTests.event()
        unbound.update(pollster="Cluster 17", fieldwork_start="2026-11-24", fieldwork_end="2026-11-26")
        unbound["event_id"] = contract.make_event_id(
            unbound["pollster"], unbound["fieldwork_start"], unbound["fieldwork_end"],
            unbound["hypothesis"], unbound["source_url"],
        )
        for polls, cluster_label_retained in ((historical, False), (historical + [unbound], True)):
            with self.subTest(cluster_label_retained=cluster_label_retained):
                payload = explorer.build_poll_explorer(polls)
                self.assert_reviewed_census(polls, payload)
                self.assertEqual(
                    "Cluster 17" in {institute["name"] for institute in payload["institutes"]},
                    cluster_label_retained,
                )

    def test_raw_observations_are_not_changed_by_projection(self):
        before = copy.deepcopy(self.polls)
        signals.build_poll_packages(self.polls)
        explorer.build_poll_explorer(self.polls)
        self.assertEqual(self.polls, before)
        source = {e["event_id"]: e for e in self.polls}
        for scenario in self.wave["scenarios"]:
            original = source[scenario["event_id"]]
            self.assertEqual(scenario["source_pollster"], original["pollster"])
            self.assertEqual(scenario["source_url"], original["source_url"])
            self.assertEqual(scenario["scenario_key"], original["scenario_key"])
            self.assertEqual([(c["published_candidate_name"],c["score"]) for c in scenario["candidates"]],
                             [(c["name"],c["score"]) for c in original["candidates"]])

    def test_candidate_history_has_one_study_and_observed_ranges_only(self):
        candidates = [{"candidate_id": c["candidate_id"], "candidate_name": c["candidate_name"]}
                      for c in self.payload["candidates"]]
        histories = signals.project_candidate_poll_history(candidates, self.polls)
        expected = {"marine-le-pen":(3,30.5,33,32.5), "jean-luc-melenchon":(3,18.5,19.5,19.5),
                    "raphael-glucksmann":(2,13,14,14), "edouard-philippe":(2,16,17,None),
                    "gabriel-attal":(1,12,12,12), "francois-hollande":(1,6.5,6.5,None)}
        for candidate_id, values in expected.items():
            rows = [row for row in histories[candidate_id]["observations"]
                    if row["fieldwork_end"] == "2026-10-22" and row["pollster"] == "Cluster17"]
            self.assertEqual(len(rows), 1)
            self.assertEqual(tuple(rows[0][key] for key in ["hypothesis_count","range_min","range_max","selected_score"]), values)
            self.assertEqual(set(rows[0]["source_urls"]), set(self.wave["source_urls"]))

    def test_both_homepages_match_python_for_every_published_event(self):
        expected_ids = [event["event_id"] for event in self.polls if python_accepts(event)]
        self.assertEqual(len(expected_ids), len(self.polls))
        yougov_id = "fce9f5e59dc2dc1d26b53f7c8aa5551ab862c7ce78140cfe3ce0f5d36b5d46f1"
        yougov = next(event for event in self.polls if event["event_id"] == yougov_id)
        self.assertEqual((yougov["reported_total"], yougov["completeness_status"]), (102, "complete"))
        # Live summaries follow the admitted evidence, not a fixed release roster.
        labels = {e["event_id"]: studies.projected_pollster(e) for e in self.polls}
        latest_end = max(e["fieldwork_end"] for e in self.polls)
        latest_pollsters = sorted({labels[e["event_id"]].strip() for e in self.polls
                                  if e["fieldwork_end"] == latest_end},
                                 key=signals.french_compatible_sort_key)
        coverage_end = max(e.get("publication_date") or e["fieldwork_end"] for e in self.polls)
        end = date.fromisoformat(coverage_end)
        month = end.year * 12 + end.month - 1 - 6
        year, month = month // 12, month % 12 + 1
        coverage_start = date(year, month, min(end.day, calendar.monthrange(year, month)[1])).isoformat()
        coverage_labels = {labels[e["event_id"]] for e in self.polls
                           if coverage_start <= (e.get("publication_date") or e["fieldwork_end"]) <= coverage_end}

        # Independent comparison oracle: neither implementation's comparison or
        # selection helper supplies the expected counts or winning scenario.
        normalize = lambda value: " ".join(unicodedata.normalize("NFKC", value).split()).lower()
        series = {}
        for event in self.polls:
            key = (normalize(labels[event["event_id"]]), event["round"], event["scenario_key"])
            candidates = series.setdefault(key, {})
            for candidate in event["candidates"]:
                name = candidate["name"]
                candidates[name] = min(candidates.get(name, event["fieldwork_end"]), event["fieldwork_end"])
        counts = {}
        for event in self.polls:
            prior = series[(normalize(labels[event["event_id"]]), event["round"], event["scenario_key"])]
            counts[event["event_id"]] = sum(prior[c["name"]] < event["fieldwork_end"] for c in event["candidates"])
        python = signals.build_poll_packages(self.polls)
        python_by_key = {p["package_key"]: p for p in python}
        for package in python:
            selected = max(package["events"], key=lambda e: counts[e["event_id"]])
            self.assertEqual(package["selected_event"]["event_id"], selected["event_id"])
            self.assertEqual(package["selected_comparable_candidate_count"], counts[selected["event_id"]])
        # Newest fieldwork, most comparables, French institute order, stable tie.
        ranked_python = sorted(python, key=lambda p: (
            -date.fromisoformat(p["fieldwork_end"]).toordinal(),
            -max(counts[e["event_id"]] for e in p["events"]),
            signals.french_compatible_sort_key(p["pollster"]), p["original_package_index"]))
        results = []
        for page in ["index.html", "en/index.html"]:
            result = run_node(HOMEPAGE_SCRIPT, {"page":page,"polls":self.polls})
            results.append(result)
            self.assertEqual(result["valid_ids"], expected_ids, page)
            self.assertIn(yougov_id, result["valid_ids"])
            self.assertEqual(result, run_node(HOMEPAGE_SCRIPT, {"page":page,"polls":self.polls}))
            self.assertEqual({p["key"]:p["ids"] for p in result["packages"]},
                             {p["package_key"]:[e["event_id"] for e in p["events"]] for p in python})
            for package in result["packages"]:
                expected = python_by_key[package["key"]]
                self.assertEqual(package["counts"],
                                 [counts[event["event_id"]] for event in expected["events"]])
                self.assertEqual(package["selected"], expected["selected_event"]["event_id"])
            self.assertEqual([p["key"] for p in result["packages"]],
                             [p["package_key"] for p in ranked_python])
            # Historical restoration/merge controls, identified by immutable IDs.
            # Later releases cannot be earlier comparators for these ballots.
            # Restoring September's observation gives October's matching ballot 11 comparables.
            yougov_october_id = "a8b5d1cac12f97bb852a3da38204cd52aca008eed9be5a4e17938411bff29166"
            yougov_october = next(p for p in result["packages"] if yougov_october_id in p["ids"])
            self.assertEqual(yougov_october["counts"], [10, 0, 11, 0, 0])
            self.assertEqual(yougov_october["selected"], yougov_october_id)
            featured = next(p for p in result["packages"] if self.h2 in p["ids"])
            self.assertEqual(featured["ids"], self.ids)
            self.assertEqual(featured["counts"], [10,10,0])
            self.assertEqual(featured["selected"], self.h2)
            self.assertEqual(result["latest"], {"fieldworkEnd": latest_end, "pollsters": latest_pollsters})
            self.assertEqual(result["coverage"], {"count": len(coverage_labels),
                                                "startDate": coverage_start, "latestDate": coverage_end})
            h1 = next(c for c in result["comparisons"] if c["id"] == self.h1)
            self.assertEqual(h1["strict"]["deltas"], [2])
            self.assertTrue(h1["formatted"]["meta"].endswith("Cluster17"))
            self.assertEqual(h1["previous"]["classification"], "POLLSTER_CHANGED")
            self.assertEqual(h1["previous"]["delta"], -2)
        for key in ("valid_ids", "latest", "coverage", "packages"):
            self.assertEqual(results[0][key], results[1][key], key)
        for key in ("strict", "previous"):
            self.assertEqual([c[key] for c in results[0]["comparisons"]],
                             [c[key] for c in results[1]["comparisons"]], key)

    def test_browser_authentication_rechecks_mutated_objects_and_complete_membership(self):
        script = r'''
require("./assets/poll-study-bindings.js");
const p=require("./polls.json"), h=p.find(e=>e.event_id.startsWith("2b452"));
FR27PollStudies.verifyCollection(p);
const errors=[];
try { h.source_url+="?changed"; FR27PollStudies.pollster(h); } catch(e){errors.push(e.message);}
try { FR27PollStudies.verifyCollection(p.filter(e=>!e.event_id.startsWith("26e5f"))); } catch(e){errors.push(e.message);}
console.log(JSON.stringify(errors));
'''
        self.assertEqual(len(run_node(script)), 2)
        self.assertEqual((ROOT/"assets/poll-study-bindings.js").read_text(encoding="utf-8"), studies.browser_script())

    def test_candidate_history_change_is_limited_to_the_thirteen_study_participants(self):
        candidates = read("candidate_signals.json")["candidates"]
        current = signals.project_candidate_poll_history(candidates, self.polls)
        raw_key = lambda e: (e["pollster"], e["fieldwork_start"], e["fieldwork_end"], e.get("sample_size"))
        with patch.object(signals, "study_package_key", raw_key), patch.object(signals, "projected_pollster", lambda e:e["pollster"]), patch.object(signals, "scenario_order", lambda e:0):
            previous = signals.project_candidate_poll_history(candidates, self.polls)
        affected = {c["candidate_id"] for s in self.wave["scenarios"] for c in s["candidates"]}
        changed = {key for key in current if current[key] != previous[key]}
        self.assertEqual(changed, affected)
        self.assertEqual(len(changed), 13)
        reduced = [key for key in current if current[key]["observation_count"] != previous[key]["observation_count"]]
        self.assertEqual(len(reduced), 9)
        for key in reduced:
            self.assertEqual(current[key]["observation_count"], previous[key]["observation_count"]-1)
        for key in current:
            unaffected = lambda h:[r for r in h["observations"] if not (r["fieldwork_end"]=="2026-10-22" and r["pollster"] in ("Cluster17","Cluster 17"))]
            self.assertEqual(unaffected(current[key]), unaffected(previous[key]))

    def test_homepage_pair_comparisons_share_the_authenticated_study(self):
        script = r'''
const fs=require("fs"), vm=require("vm");
const input=JSON.parse(fs.readFileSync(0,"utf8"));
const source=fs.readFileSync(input.page,"utf8").replace(/\r\n/g,"\n");
const context={polls:input.polls,URL, result:null,collator:new Intl.Collator("fr")};
vm.createContext(context);
vm.runInContext(fs.readFileSync("assets/poll-study-bindings.js","utf8"),context);
vm.runInContext(fs.readFileSync("assets/public-poll-citations.js","utf8"),context);
let code="";
for(const name of ["safeSourceUrl","normalizeSourceKey","recordSignature","normalizeEvent","compareHypotheses","pairKey","findComparisons","groupPollWaves"]){
 const pad=name==="safeSourceUrl"?"    ":"      ";
 const start=source.indexOf(pad+"function "+name+"(");
 if(start<0)throw Error(name);
 const end=source.indexOf("\n"+pad+"}",start)+pad.length+2;
 code+=source.slice(start,end)+"\n";
}
vm.runInContext(code+"result=groupPollWaves(polls).filter(w=>w.fieldworkEnd==='2026-10-22'&&w.pollster==='Cluster17');",context);
console.log(JSON.stringify(context.result));
'''
        for page in ["index.html","en/index.html"]:
            result = run_node(script,{"page":page,"polls":self.polls})
            self.assertEqual(len(result),1)
            self.assertEqual([h["hLabel"] for h in result[0]["hypotheses"]],["H2","H1","H3"])
            self.assertGreaterEqual(len(result[0]["comparisons"]),1)

    def test_event_fragments_open_their_parent_scenario(self):
        script = r'''
const fs=require("fs"),vm=require("vm");
const source=fs.readFileSync("assets/poll-page.js","utf8");
const start=source.indexOf("  const openFromHash = ");
const end=source.indexOf("\n  };",start)+5;
let opened=null;
const parent={id:"scenario-3"}, anchor={closest:()=>parent};
const context={window:{location:{hash:"#scenario-"+"a".repeat(64)}},document:{getElementById:()=>anchor},openScenario:(node)=>opened=node.id};
vm.createContext(context);
vm.runInContext(source.slice(start,end)+";openFromHash();",context);
console.log(JSON.stringify(opened));
'''
        self.assertEqual(run_node(script),"scenario-3")

    def test_canonical_and_legacy_fragments_and_route_indexing(self):
        from lxml import html
        canonical = ROOT / pages.page_file_from_url(self.wave["page_path_fr"])
        doc = html.fromstring(canonical.read_text(encoding="utf-8"))
        self.assertIn(self.h2, doc.get_element_by_id("scenario-1").text_content())
        for event_id in self.ids:
            anchor = doc.get_element_by_id("scenario-" + event_id)
            self.assertIn(event_id, anchor.getparent().text_content())
        manifest = read("poll_pages_manifest.json")
        cluster_routes = [route for route in manifest["compatibility_pages"]
                          if route["wave_id"] == self.binding["compatibility"]["wave_id"]]
        self.assertEqual(len(cluster_routes), 1)
        self.assertNotIn(self.binding["compatibility"]["wave_id"], [p["wave_id"] for p in manifest["pages"]])
        for language in ["fr", "en"]:
            legacy = self.binding["compatibility"][f"page_path_{language}"]
            target = "https://france2027.app" + self.wave[f"page_path_{language}"]
            doc = html.fromstring((ROOT/pages.page_file_from_url(legacy)).read_text(encoding="utf-8"))
            self.assertEqual(doc.xpath('//link[@rel="canonical"]/@href'), [target])
            self.assertEqual(doc.xpath('//meta[@name="robots"]/@content'), ["noindex,follow"])
            self.assertEqual({x for x in doc.xpath('//link[@rel="alternate"]/@hreflang')}, {"fr","en","x-default"})
            for index,event_id in enumerate(self.binding["compatibility"]["legacy_scenario_event_ids"],1):
                self.assertEqual(doc.get_element_by_id(f"scenario-{index}").xpath('.//a/@href'), [target+"#scenario-"+event_id])
            registry = read("route_registry.json")
            self.assertIn(legacy, [p["path"] for p in registry["compatibility_pages"]])
            self.assertNotIn(legacy, [p["path"] for p in registry["routes"]])
            self.assertNotIn("https://france2027.app"+legacy, (ROOT/"sitemap-polls.xml").read_text(encoding="utf-8"))
        # Lab's exact-ballot series now consumes the same canonical institute.
        source = (ROOT/"assets/polling-lab.js").read_text(encoding="utf-8")
        start = source.index("  function sharedComparableSeriesKey(")
        end = source.index("\n  }", start)+4
        key = run_node(source[start:end]+"\nconsole.log(JSON.stringify(sharedComparableSeriesKey("+json.dumps(self.wave)+","+json.dumps(self.wave["scenarios"][1])+")));" )
        self.assertEqual(key, "Cluster17\0"+self.wave["scenarios"][1]["scenario_key"])


class HistoricalIfopPermalinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.review = next(row for row in studies.permalink_reviews() if row["notice_id"] == "10284")
        cls.previous = read("test_fixtures/fr27_polling/notice_10284_previous_events.json")
        cls.wave = next(w for w in read("poll_explorer.json")["waves"]
                        if w["wave_id"] == cls.review["canonical_wave_id"])

    def test_source_review_reproduces_historical_ids_and_ballot_mapping(self):
        corrections = {
            row["previous_event_id"]: row
            for row in read("fr27_post_audit_first_round_corrections.json")["corrections"]
            if row.get("previous_event_id")
        }
        current = {r["event_id"]: r for r in read("polls.json")
                   if "/10284-" in r["source_url"]}
        old_package, = signals.build_poll_packages(self.previous)
        new_package, = signals.build_poll_packages(list(current.values()))
        self.assertEqual(explorer.make_wave_id(old_package["package_key"]), self.review["wave_id"])
        self.assertEqual(explorer.make_wave_id(new_package["package_key"]), self.review["canonical_wave_id"])
        self.assertEqual((old_package["sample_size"], new_package["sample_size"]), (1597, 1393))
        self.assertEqual([row["legacy_event_id"] for row in self.review["scenarios"]],
                         [event["event_id"] for event in old_package["events"]])
        position = {row["event_id"]: index for index, row in enumerate(self.wave["scenarios"], 1)}
        self.assertEqual([position[r["canonical_event_id"]] for r in self.review["scenarios"]],
                         [1, 2, 3, 4, 6, 7, 8, 9, 5, 10])
        for scenario, prior in zip(self.review["scenarios"], self.previous, strict=True):
            with self.subTest(locator=scenario["source_locator"]):
                review = corrections[prior["event_id"]]
                self.assertEqual(review["source_locator"], scenario["source_locator"])
                self.assertEqual(review["canonical_event_id"], scenario["canonical_event_id"])
                self.assertIn(f'page {scenario["source_page"]} proves', review["review_reason"])
                corrected = current[scenario["canonical_event_id"]]
                self.assertEqual(prior["source_url"], corrected["source_url"])
                self.assertEqual(corrected["source_url"], review["source_url"])
                old_names = {entry["name"] for entry in prior["candidates"]}
                new_names = {entry["name"] for entry in corrected["candidates"]}
                if review["action"] == "supersede_event":
                    self.assertNotIn(prior["event_id"], current)
                    self.assertEqual(new_names - old_names, {"François Ruffin"})
                    self.assertFalse(old_names - new_names)
                else:
                    self.assertEqual(prior["event_id"], corrected["event_id"])
                    self.assertEqual(old_names, new_names)

    def test_restored_routes_resolve_to_existing_ballots_without_indexing(self):
        from lxml import html
        manifest = read("poll_pages_manifest.json")
        registry = read("route_registry.json")
        self.assertEqual(manifest["compatibility_page_count"], 2 * len(manifest["compatibility_pages"]))
        self.assertNotIn(self.review["wave_id"], [page["wave_id"] for page in manifest["pages"]])
        for lang in ("fr", "en"):
            path = self.review["page_path_" + lang]
            current_path = self.wave["page_path_" + lang]
            canonical = "https://france2027.app" + current_path
            document = html.fromstring((ROOT / pages.page_file_from_url(path)).read_text("utf8"))
            target = html.fromstring((ROOT / pages.page_file_from_url(current_path)).read_text("utf8"))
            self.assertEqual(document.xpath('//link[@rel="canonical"]/@href'), [canonical])
            self.assertEqual(document.xpath('//meta[@name="robots"]/@content'), ["noindex,follow"])
            self.assertEqual(document.xpath('//a[@data-poll-permalink-study]/@href'), [canonical])
            for number, scenario in enumerate(self.review["scenarios"], 1):
                old_id = "scenario-" + scenario["legacy_event_id"]
                new_id = "scenario-" + scenario["canonical_event_id"]
                section = document.get_element_by_id(f"scenario-{number}")
                self.assertIs(document.get_element_by_id(old_id).getparent(), section)
                self.assertEqual(section.xpath(".//a/@href"), [canonical + "#" + new_id])
                self.assertTrue(target.get_element_by_id(new_id).xpath("ancestor::details[@data-scenario-index]"))
            self.assertIn(path, {route["path"] for route in registry["compatibility_pages"]})
            self.assertNotIn(path, {route["path"] for route in registry["routes"]})
            self.assertNotIn("https://france2027.app" + path, (ROOT / "sitemap-polls.xml").read_text("utf8"))

    def test_builder_refuses_to_delete_unmapped_public_study_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            previous = read("poll_pages_manifest.json")
            historical_file = pages.page_file_from_url(self.review["page_path_fr"])
            target = output / historical_file
            target.parent.mkdir(parents=True)
            target.write_text("published", encoding="utf-8")
            manifest = output / pages.MANIFEST_NAME
            manifest.write_text(json.dumps(previous), encoding="utf-8")
            expected = pages._registered_page_files(previous)
            with self.assertRaisesRegex(pages.PollPageError, "require reviewed compatibility"):
                pages._remove_stale_registered_pages(output, expected - {historical_file})
            self.assertEqual(target.read_text("utf8"), "published")
            # A corrected wave can replace the analytical route once both old
            # paths have explicit compatibility artifacts in the new build.
            prior_route = next(p for p in previous["compatibility_pages"] if p["wave_id"] == self.review["wave_id"])
            previous["compatibility_pages"].remove(prior_route)
            previous["pages"].append(prior_route)
            manifest.write_text(json.dumps(previous), encoding="utf-8")
            self.assertEqual(pages._remove_stale_registered_pages(output, expected), [])
            with self.assertRaisesRegex(pages.PollPageError, "require reviewed compatibility"):
                pages._remove_stale_registered_pages(output, expected - {historical_file})

if __name__ == "__main__":
    unittest.main()
