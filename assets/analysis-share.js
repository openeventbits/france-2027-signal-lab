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
      status.textContent = share.dataset.copySuccess;
    } catch {
      fallback.hidden = false;
      input.focus();
      input.select();
      status.textContent = share.dataset.copyError;
    }
  });
}
