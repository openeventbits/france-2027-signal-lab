/* Historical poll URLs are static Pages documents with real fallback links. */
(() => {
  "use strict";

  const study = document.querySelector("[data-poll-permalink-study]");
  if (!study) return;

  const fragment = window.location.hash.slice(1);
  const known = /^scenario-(?:[1-9][0-9]*|[a-f0-9]{64})$/.test(fragment)
    ? document.getElementById(fragment)?.closest("section")
    : null;
  const scenario = known?.querySelector("[data-poll-permalink-target]");
  const destination = new URL((scenario || study).href);
  if (destination.origin !== window.location.origin) return;

  destination.search = window.location.search;
  window.location.replace(destination.href);
})();
