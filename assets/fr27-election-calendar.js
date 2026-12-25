/* The announced 2027 election calendar, pending the decree convening voters. */
(() => {
  "use strict";

  const dayMilliseconds = 86400000;
  const parisDate = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Europe/Paris",
    year: "numeric",
    month: "numeric",
    day: "numeric"
  });

  const targets = Object.freeze([
    Object.freeze({
      key: "sponsorship",
      label: "Candidate sponsorship deadline",
      date: "2027-03-05",
      cutoffUtc: Date.parse("2027-03-05T18:00:00+01:00")
    }),
    Object.freeze({ key: "first", label: "First round", date: "2027-04-11" }),
    Object.freeze({ key: "second", label: "Second round if required", date: "2027-04-25" })
  ]);

  function snapshot(now = new Date()) {
    const parts = Object.fromEntries(
      parisDate.formatToParts(now).map(({ type, value }) => [type, Number(value)])
    );
    // Compare civil dates on a UTC scale so every Paris calendar day has equal weight.
    const today = Date.UTC(parts.year, parts.month - 1, parts.day);
    return targets.map(target => {
      const targetDay = Date.parse(target.date);
      return {
        ...target,
        daysRemaining: Math.max(0, (targetDay - today) / dayMilliseconds),
        isTargetDay: targetDay === today,
        held: target.cutoffUtc === undefined ? today > targetDay : now.getTime() >= target.cutoffUtc
      };
    });
  }

  function watch(refresh) {
    refresh();
    // Paris midnight and the sponsorship cutoff both fall on a UTC minute boundary.
    function tick() {
      setTimeout(() => {
        refresh();
        tick();
      }, 60000 - Date.now() % 60000);
    }
    tick();
  }

  globalThis.FR27ElectionCalendar = Object.freeze({
    snapshot,
    firstRoundDays: now => snapshot(now).find(target => target.key === "first").daysRemaining,
    watch
  });
})();
