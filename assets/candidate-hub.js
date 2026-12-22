(() => {
  "use strict";

  const search = document.querySelector("[data-candidate-search]");
  const category = document.querySelector("select[data-candidate-status]");
  const status = document.querySelector("[data-candidate-visible-count]");
  const reset = document.querySelector("[data-candidate-reset]");
  const fallback = document.querySelector("[data-candidate-filter-fallback]");
  const disclosure = document.querySelector("[data-candidate-disclosure]");
  const toggle = document.querySelector("[data-candidate-potential-toggle]");
  const legend = document.querySelector("[data-candidate-legend]");
  const archive = document.querySelector("[data-candidate-archive-directory]");
  const dock = document.getElementById("candidate-app-hud");
  const dockToggle = document.getElementById("fr27-app-hud-toggle");
  if (!search || !category || !status || !reset || !disclosure || !toggle || !legend || !archive) return;

  const normalize = value => value
    .toLowerCase()
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .replace(/œ/g, "oe")
    .replace(/æ/g, "ae")
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();

  const words = text => text ? text.split(" ") : [];
  const matches = (name, query) => {
    if (query.length === 1) return name.some(word => word.includes(query[0]));
    const remaining = [...name];
    return query.every(token => {
      const index = remaining.findIndex(word => word.startsWith(token));
      if (index === -1) return false;
      remaining.splice(index, 1);
      return true;
    });
  };
  const index = elements => Array.from(elements, node => ({
    node,
    name: words(normalize(node.dataset.candidateName || ""))
  }));
  const cards = index(document.querySelectorAll("[data-candidate-card]"));
  const archives = index(archive.querySelectorAll("[data-candidate-archive-record]"));
  const desktop = window.matchMedia("(min-width: 1350px)");
  const tablet = window.matchMedia("(min-width: 760px)");
  const visibleLimit = () => desktop.matches ? 20 : tablet.matches ? 12 : 8;
  let expanded = false;

  const render = () => {
    // Match the longest prefix first so each token has a distinct name part.
    const query = words(normalize(search.value)).sort((a, b) => b.length - a.length);
    const selected = category.value;
    const filtered = Boolean(search.value.trim() || selected);
    const showArchive = selected === "archived";
    const limit = visibleLimit();
    const focused = document.activeElement?.closest("[data-candidate-card]");
    let count = 0;

    cards.forEach(({ node: card, name }, index) => {
      const show = !showArchive && (filtered
        ? matches(name, query) && (!selected || card.dataset.candidateStatus === selected)
        : expanded || index < limit);
      card.hidden = !show;
      if (show) count += 1;
    });

    archive.hidden = !showArchive;
    for (const { node, name } of archives) {
      const show = showArchive && matches(name, query);
      node.hidden = !show;
      if (show) count += 1;
    }
    if (showArchive && count === 0) archive.hidden = true;
    legend.hidden = showArchive || count === 0;

    disclosure.hidden = filtered || cards.length <= limit;
    toggle.setAttribute("aria-expanded", String(expanded));
    toggle.textContent = expanded ? toggle.dataset.expandedLabel : toggle.dataset.collapsedLabel;

    reset.hidden = !filtered;
    const message = !filtered ? "" : count === 0 ? status.dataset.empty :
      (count === 1 ? status.dataset.one : status.dataset.many)
        .replace("{count}", new Intl.NumberFormat(document.documentElement.lang).format(count));
    if (status.textContent !== message) status.textContent = message;

    if (focused?.hidden) (disclosure.hidden ? search : toggle).focus();
  };

  search.addEventListener("input", render);
  category.addEventListener("change", render);
  reset.addEventListener("click", () => {
    search.value = "";
    category.value = "";
    search.focus();
    render();
  });

  toggle.addEventListener("click", () => {
    expanded = !expanded;
    render();
    if (expanded) {
      const firstRevealed = cards[visibleLimit()]?.node;
      firstRevealed?.querySelector(".candidate-hub-open")?.focus({ preventScroll: true });
      firstRevealed?.scrollIntoView({ block: "start", behavior: "instant" });
    } else {
      toggle.focus({ preventScroll: true });
      toggle.scrollIntoView({ block: "center", behavior: "instant" });
    }
  });

  // Native focus scrolling targets the viewport edge, which can sit behind the
  // fixed dock. Only adjust focus on this directory, and only if it is covered.
  document.querySelector(".candidate-shell").addEventListener("focusin", event => {
    const target = event.target;
    if (!dock || dock.contains(target)) return;
    window.requestAnimationFrame(() => {
      if (document.activeElement !== target) return;
      const dockTop = Math.min(
        dock.getBoundingClientRect().top,
        dockToggle?.getBoundingClientRect().top ?? Infinity
      );
      const overlap = target.getBoundingClientRect().bottom - dockTop;
      if (overlap > 0) window.scrollBy({ top: overlap + 10, behavior: "instant" });
    });
  });

  desktop.addEventListener("change", render);
  tablet.addEventListener("change", render);
  render();
  search.disabled = false;
  category.disabled = false;
  if (fallback) fallback.hidden = true;
})();
