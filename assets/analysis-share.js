"use strict";

for (const share of document.querySelectorAll("[data-analysis-share]")) {
  const button = share.querySelector("[data-copy-link]");
  const status = share.querySelector("[role='status']");
  const fallback = share.querySelector("[data-copy-fallback]");
  const input = fallback.querySelector("input");

  button.hidden = false;
  button.addEventListener("click", async () => {
    status.textContent = "";
    try {
      await navigator.clipboard.writeText(input.value);
      fallback.hidden = true;
      window.FR27Analytics?.track("share_action", {method: "article_copy"});
      status.textContent = share.dataset.copySuccess;
    } catch {
      fallback.hidden = false;
      input.focus();
      input.select();
      status.textContent = share.dataset.copyError;
    }
  });
}

// A clean permalink stays usable without JavaScript. Copy actions use only
// builder-owned values, never query parameters from the reader's browser.
for (const group of document.querySelectorAll(".chart-actions")) {
  group.querySelector(".chart-link").hidden = true;
  const input = group.querySelector("input");
  const status = group.querySelector("[role=status]");
  let trigger;
  let request = 0;
  for (const button of group.querySelectorAll("[data-chart-copy]")) {
    button.hidden = false;
    button.addEventListener("click", async () => {
      const ticket = ++request;
      const value = button.dataset.chartCopy;
      status.textContent = "";
      input.hidden = true;
      try {
        await navigator.clipboard.writeText(value);
        if (ticket === request) {
          status.textContent = group.dataset.success;
          const method = value === group.querySelector(".chart-link").href ? "chart_copy" : "citation_copy";
          window.FR27Analytics?.track("share_action", {method});
        }
      } catch {
        if (ticket !== request) return;
        trigger = button;
        input.value = value;
        input.hidden = false;
        input.focus();
        input.select();
        status.textContent = group.dataset.manual;
      }
    });
  }
  input.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      input.hidden = true;
      status.textContent = "";
      trigger?.focus();
    }
  });
}

// Both translated editions use the same chart keys. Do not transfer arbitrary hashes.
function syncArticleLanguageLinks() {
  const hash = window.location.hash;
  const chart = document.getElementById(hash.slice(1));
  const fragment = chart?.matches(".analysis-figure h3[id]") ? hash : "";
  for (const link of document.querySelectorAll(".candidate-language a[hreflang]")) {
    link.hash = fragment;
  }
}
syncArticleLanguageLinks();
window.addEventListener("hashchange", syncArticleLanguageLinks);
