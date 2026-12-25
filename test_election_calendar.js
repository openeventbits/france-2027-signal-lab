"use strict";

const assert = require("node:assert/strict");
const seeds = require("./campaign_event_institutional_seeds.json");
const published = require("./campaign_events.json");
require("./assets/fr27-election-calendar.js");

const calendar = globalThis.FR27ElectionCalendar;
const targets = instant => Object.fromEntries(
  calendar.snapshot(new Date(instant)).map(target => [target.key, target])
);
const announced = targets("2026-12-25T12:00:00Z");
const expected = {
  sponsorship_deadline: "2027-03-05T18:00:00+01:00",
  first_round: "2027-04-11",
  second_round: "2027-04-25"
};
for (const records of [seeds.seeds, published.institutional_milestones]) {
  assert.deepEqual(Object.fromEntries(records.map(record =>
    [record.event_type, record.scheduled_start]
  )), expected);
}
assert.equal(announced.first.date, expected.first_round);
assert.equal(announced.second.date, expected.second_round);
assert.equal(announced.sponsorship.date, expected.sponsorship_deadline.slice(0, 10));
assert.equal(announced.sponsorship.cutoffUtc, Date.parse(expected.sponsorship_deadline));

const firstRound = [
  ["2026-12-24T23:00:00Z", 107, false, false],
  ["2026-12-25T22:59:59.999Z", 107, false, false],
  ["2026-12-25T23:00:00Z", 106, false, false],
  ["2027-03-27T22:59:59.999Z", 15, false, false],
  ["2027-03-27T23:00:00Z", 14, false, false],
  ["2027-03-28T00:59:59.999Z", 14, false, false],
  ["2027-03-28T01:00:00Z", 14, false, false],
  ["2027-03-28T22:00:00Z", 13, false, false],
  ["2027-04-10T21:59:59.999Z", 1, false, false],
  ["2027-04-10T22:00:00Z", 0, true, false],
  ["2027-04-11T22:00:00Z", 0, false, true]
];
for (const [instant, days, isTargetDay, held] of firstRound) {
  const target = targets(instant).first;
  assert.equal(target.daysRemaining, days, instant);
  assert.equal(calendar.firstRoundDays(new Date(instant)), days, instant);
  assert.equal(target.isTargetDay, isTargetDay, instant);
  assert.equal(target.held, held, instant);
}

const beforeCutoff = targets("2027-03-05T16:59:59.999Z").sponsorship;
assert.equal(beforeCutoff.daysRemaining, 0);
assert.equal(beforeCutoff.isTargetDay, true);
assert.equal(beforeCutoff.held, false);
assert.equal(targets("2027-03-05T17:00:00Z").sponsorship.held, true);
assert.equal(targets("2027-04-24T22:00:00Z").second.isTargetDay, true);
assert.equal(targets("2027-04-25T22:00:00Z").second.held, true);
console.log("Election dates, Paris day boundaries, sponsorship cutoff and post-election states passed.");
