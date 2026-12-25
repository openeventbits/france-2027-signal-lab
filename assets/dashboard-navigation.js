(() => {
  "use strict";
  const element = document.getElementById("published-dashboard-navigation");
  if (!element) return;
  const routes = JSON.parse(element.textContent);
  const language = () => (globalThis.FR27I18N?.localeTag ||
    document.documentElement.lang).toLowerCase().startsWith("en") ? "en" : "fr";
  const hub = family => routes.hubs[family]?.[language()] || "";
  const detail = (family, id) => routes[family]?.[id]?.[language()] || "";
  const poll = eventId => {
    const association = Object.hasOwn(routes.events, eventId) ? routes.events[eventId] : null;
    return association
      ? `${routes.waves[association[0]][language()]}#scenario-${association[1]}`
      : hub("polls");
  };
  function localize() {
    const lang = language();
    const fr = lang === "fr";
    const labels = routes.labels[lang];
    const brand = document.querySelector(".dashboard-brand");
    brand.href = routes.introductions[lang];
    brand.setAttribute("aria-label", "France 2027 Signal Lab — " + (fr ? "Accueil" : "Home"));
    document.getElementById("fr27-section-menu").setAttribute("aria-label", fr ? "Sections du site" : "Site sections");
    const quick = document.querySelector(".fr27-quick");
    quick.setAttribute("aria-label", fr ? "Explorer" : "Explore");
    quick.querySelectorAll(".fr27-destinations a").forEach((link, index) => {
      const family = ["polls", "analysis"][index];
      link.href = hub(family);
      link.textContent = window.FR27I18N.t("navigation.hub_" + family).replace(/\s*→$/, "");
    });
    const feature = quick.querySelector(".fr27-feature");
    const article = routes.featured[lang];
    if (feature && article) {
      feature.querySelector("strong").textContent = fr ? "À lire" : "Latest analysis";
      feature.querySelector("a").href = article.url;
      feature.querySelector("a").textContent = article.title;
    }
    document.querySelector(".masthead-countdown-date span").textContent = fr
      ? "11 avr. 2027 · date annoncée" : "11 Apr 2027 · announced date";
    document.getElementById("election-date-status").textContent = fr
      ? "Premier tour annoncé le 11 avril et, si nécessaire, second tour le 25 avril 2027. Le décret de convocation fixera les dates."
      : "First round announced for 11 April and, if required, second round for 25 April 2027. The decree convening voters will set the dates.";
    document.querySelector(".hypothesis-label").textContent = labels.scenario;
    document.querySelectorAll("#race-poll-tabs,#bars").forEach(node =>
      node.setAttribute("aria-label", labels.reported_scores));
    document.querySelectorAll('meta[name="description"],meta[property="og:description"],meta[name="twitter:description"]')
      .forEach(node => { node.content = labels.description; });
    document.querySelectorAll('meta[property="og:title"],meta[name="twitter:title"]')
      .forEach(node => { node.content = document.title; });
  }
  window.FR27DashboardNavigation = Object.freeze({hub, detail, poll, localize});
})();
