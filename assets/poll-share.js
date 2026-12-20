/* Read the live evidence link on every click, including after a scenario change. */
(() => {
  "use strict";
  const source = document.getElementById("race-source");
  if (!source) return;

  const french = () => document.documentElement.lang === "fr";
  const button = document.createElement("button");
  button.type = "button";
  button.className = "fr27-copy-poll";
  button.setAttribute("aria-live", "polite");
  const input = document.createElement("input");
  input.type = "text";
  input.readOnly = true;
  input.className = "fr27-poll-link";
  source.after(button, input);

  let timeout;
  function scenario() {
    const url = new URL(source.href, location.href);
    return !source.hidden && url.origin === location.origin &&
      /^\/(?:en\/)?sondages\/[^/]+\/$/.test(url.pathname) &&
      /^#scenario-\d+$/.test(url.hash) ? url.href : "";
  }

  function reset() {
    clearTimeout(timeout);
    button.textContent = french() ? "Copier le lien" : "Copy link";
    input.setAttribute("aria-label", french() ? "Lien du scénario à copier" : "Scenario link to copy");
    button.hidden = !scenario();
    input.hidden = true;
    input.value = "";
  }
  reset();
  document.addEventListener("fr27:locale", reset);
  new MutationObserver(reset).observe(source, {
    attributes: true, attributeFilter: ["href", "hidden"]
  });
  button.addEventListener("click", async () => {
    const url = scenario();
    if (!url) return reset();
    try {
      await navigator.clipboard.writeText(url);
      if (scenario() !== url) return;
      input.hidden = true;
      window.FR27Analytics?.track("share_action", {method: "scenario_copy"});
      button.textContent = french() ? "Lien copié" : "Copied";
      clearTimeout(timeout);
      timeout = setTimeout(reset, 2500);
    } catch {
      if (scenario() !== url) return;
      input.value = url;
      input.hidden = false;
      input.focus();
      input.select();
    }
  });
  input.addEventListener("blur", reset);
  input.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      reset();
      button.focus();
    }
  });
})();
