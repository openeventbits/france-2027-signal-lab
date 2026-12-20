(() => {
  "use strict";
  if (window.FR27Analytics) return;
  const PRODUCTION_HOST = "france2027.app";
  const API_HOST = "https://eu.i.posthog.com";
  const PROJECT_TOKEN = "phc_pMNSSA2jsB9dXsYcFy8ewngmRtasgG7Wa4szeSojfzkh";
  const CONSENT_KEY = "fr27_analytics_consent";
  // Release gate. Expanding beyond the two dashboards requires separate approval.
  const SITEWIDE = false;
  const SCOPE_KEY = "fr27_analytics_scope";
  const locale = document.documentElement.lang.startsWith("en") ? "en" : "fr";
  // Only visible copy follows language changes. Measurement keeps its original scope.
  const copy = (fr, en) => ({fr, en});
  const captions = new WeakMap();
  function localize(node) {
    const text = captions.get(node);
    if (text) node.textContent = document.documentElement.lang.startsWith("en") ? text.en : text.fr;
  }
  const origin = "https://" + PRODUCTION_HOST;
  const isProduction = () => window.location.hostname === PRODUCTION_HOST &&
    location.origin === origin && window.top === window && !document.prerendering;

  // Only static route classes and explicitly reviewed articles leave the browser.
  // No URL, title, query, fragment, candidate, issue or selected scenario.
  function classify(path) {
    const local = path.replace(/^\/en\//, "/");
    if (local === "/") return "home";
    const parts = local.split("/");
    const family = new Map([
      ["sondages", "poll"], ["candidates", "candidate"], ["agenda", "agenda"],
      ["enjeux", "issue"], ["issues", "issue"], ["analyses", "analysis"], ["analysis", "analysis"]
    ]).get(parts[1]);
    if (!family || !local.endsWith("/")) return "";
    if (parts.length === 3) return family + "_hub";
    if (family === "poll" && parts[2] === "documents") return "poll_document";
    return family === "analysis" ? "article" : family + "_detail";
  }
  const canonical = document.querySelector('link[rel="canonical"]')?.href;
  const path = location.pathname.replace(/\/index\.html$/, "/");
  const page = canonical === origin + path ? classify(path) : "";
  if (!page || (!SITEWIDE && page !== "home")) return;

  const allowed = {
    workspace_open: {source: ["initial", "navigation"],
      workspace: ["candidates", "agenda", "events", "issues", "news", "campaign", "policy"]},
    candidate_dossier_open: {},
    poll_detail_open: {},
    campaign_event_open: {},
    evidence_open: {context: ["article", "poll_detail", "poll_document", "candidate_detail", "issue_detail", "agenda_detail"]},
    outbound_source_click: {context: ["article", "evidence"]},
    share_action: {method: ["chart_download", "chart_copy", "citation_copy", "article_copy", "scenario_copy"]},
    professional_conversion: {action: ["contact_email_copy"]}
  };
  const campaigns = {
    utm_source: ["linkedin", "x", "bluesky", "newsletter", "rss", "github"],
    utm_medium: ["organic_social", "social", "email", "referral", "feed"],
    utm_campaign: ["fr27_weekly", "fr27_analysis", "fr27_polls"],
    utm_content: ["matched_publishers", "chart", "method", "article", "briefing"]
  };
  function captureCampaign() {
    const result = {};
    if (!isProduction() || readConsent() !== "granted") return result;
    const params = new URLSearchParams(location.search);
    for (const [key, values] of Object.entries(campaigns)) {
      const all = params.getAll(key);
      if (all.length === 1 && values.includes(all[0])) result[key] = all[0];
    }
    return result;
  }
  function channel() {
    if (!document.referrer) return "direct_or_unknown";
    try {
      const host = new URL(document.referrer).hostname.replace(/^www\./, "");
      if (host === PRODUCTION_HOST) return "internal";
      if (["google.fr", "google.com", "bing.com", "duckduckgo.com"].includes(host)) return "search";
      if (["linkedin.com", "lnkd.in", "x.com", "t.co", "bsky.app", "facebook.com"].includes(host)) return "social";
    } catch { return "direct_or_unknown"; }
    return "referral";
  }
  let blocked = false;
  let viewId = "";
  let engaged = false;
  function readConsent() {
    if (blocked) return "denied";
    try {
      const value = localStorage.getItem(CONSENT_KEY);
      if (value === "denied") return "denied";
      if (value === "granted" && (!SITEWIDE || localStorage.getItem(SCOPE_KEY) === "site-v1")) return "granted";
    } catch { /* Storage restrictions must fail closed. */ }
    return "unknown";
  }
  // Use the existing EU project via explicit event bodies. Never load an SDK
  // that can enrich events with URLs, cookies, page titles or cross-page IDs.
  function send(event, fields = {}) {
    if (!isProduction() || !viewId || readConsent() !== "granted") return false;
    try {
      const properties = {
        $process_person_profile: false, $geoip_disable: true,
        locale, page_type: page, referrer_group: channel(),
        viewport: innerWidth < 768 ? "small" : "large",
        ...captureCampaign(), ...fields
      };
      if (page === "article") {
        const id = document.querySelector(".analysis-article")?.dataset.publicationId;
        if (id === "david-lisnard") properties.article = "2026-12-15";
        if (id === "david-lisnard-electorate") properties.article = "2026-12-16";
      }
      fetch(API_HOST + "/i/v0/e/", {
        method: "POST", credentials: "omit", referrerPolicy: "no-referrer",
        redirect: "error", keepalive: true, headers: {"Content-Type": "application/json"},
        body: JSON.stringify({api_key: PROJECT_TOKEN, distinct_id: viewId, event, properties})
      }).catch(() => {});
      return true;
    } catch { return false; }
  }
  function pageview() {
    if (!isProduction() || readConsent() !== "granted" || viewId) return false;
    try { viewId = crypto.randomUUID(); } catch { return false; }
    return send("$pageview");
  }
  function track(event, data = {}) {
    if (!Object.hasOwn(allowed, event) || typeof event !== "string") return false;
    const fields = {};
    for (const [key, options] of Object.entries(allowed[event])) {
      if (options.includes(data?.[key])) fields[key] = data[key];
    }
    if (event === "share_action" && !fields.method) return false;
    const deliberate = ["evidence_open", "outbound_source_click", "candidate_dossier_open", "poll_detail_open"].includes(event);
    if (deliberate && !engaged) fields.first_evidence_action = true;
    const sent = send(event, fields);
    if (sent && deliberate) engaged = true;
    return sent;
  }
  function reset() {
    viewId = "";
    engaged = false;
  }
  function setConsent(granted) {
    if (!isProduction()) return;
    blocked = granted !== true;
    if (blocked) reset();
    try {
      if (SITEWIDE && !blocked) localStorage.setItem(SCOPE_KEY, "site-v1");
      localStorage.setItem(CONSENT_KEY, blocked ? "denied" : "granted");
      if (blocked) localStorage.removeItem(SCOPE_KEY);
    } catch { blocked = true; reset(); return; }
    if (pageview()) window.dispatchEvent(new Event("fr27:analytics-ready"));
  }

  const sources = [
    "a.candidate-signals-source-link[href]", "a.candidate-signals-scrutiny-source[href]",
    "a.hybrid-events-dossier-source[href]", "a.hybrid-runoff-source[href]",
    "a.pe-source-link[href]", "a.freshness-source[href]", ".top-media-source-link a[href]",
    "a#race-source[href]", ".analysis-article p a[href]", "a.candidate-source-link",
    ".poll-detail-scenario-foot a", ".poll-detail-source-cta", ".agenda-evidence-external",
    ".issue-evidence-external", ".changes-ledger-source", ".candidate-news-item h4 a"
  ].join(",");
  function onClick(event) {
    if (!viewId || event.defaultPrevented || !(event.target instanceof Element)) return;
    const link = event.target.closest("a[href]");
    if (!link) return;
    if (link.matches(".chart-actions .chart-download[download]")) {
      track("share_action", {method: "chart_download"});
      return;
    }
    if (!["http:", "https:"].includes(link.protocol)) return;
    if (link.origin === origin) {
      if (link.pathname === path || link.hreflang) return;
      const context = classify(link.pathname);
      if (allowed.evidence_open.context.includes(context)) track("evidence_open", {context});
    } else if (link.matches(sources) && !link.closest("[data-analysis-share]")) {
      track("outbound_source_click", {context: page === "article" ? "article" : "evidence"});
    }
  }

  function element(tag, text) {
    const node = document.createElement(tag);
    if (text) { captions.set(node, text); localize(node); }
    if (tag === "button") node.type = "button";
    return node;
  }
  function prompt(trigger) {
    document.getElementById("fr27-analytics-consent")?.remove();
    const panel = element("section");
    panel.id = "fr27-analytics-consent";
    panel.tabIndex = -1;
    panel.setAttribute("aria-labelledby", "fr27-consent-label");
    const title = element("strong", copy("Statistiques facultatives", "Optional analytics"));
    title.id = "fr27-consent-label";
    const body = element("p", copy(
      "Autoriser PostHog (UE) à mesurer les visites, les sources de trafic et les actions sur ce site ?",
      "Allow PostHog (EU) to measure visits, traffic sources and actions on this site?"));
    const details = element("details");
    details.append(element("summary", copy("Détails et confidentialité", "Details and privacy")),
      element("p", copy(
        "Un identifiant aléatoire par page relie les actions à la visite. Aucun nom de candidat, recherche ou lien complet n’est envoyé. Modifiez votre choix via Contact (enveloppe).",
        "A random ID links actions within one page. No candidate names, searches or full links are sent. Change your choice under Contact (envelope).")),
      element("p", copy(
        "Mesure serveur distincte, si activée : sans cookie, identifiant pseudonyme renouvelé chaque jour, conservation jusqu’à trois mois, sans adresse IP ni agent utilisateur bruts dans ce jeu de données.",
        "Separate server measurement, if active, uses no cookies and a daily pseudonymous ID. Its dataset excludes raw IPs and user agents and is retained up to three months.")));
    const actions = element("div");
    function dismiss() {
      panel.remove();
      if (trigger?.isConnected) trigger.focus({preventScroll: true});
    }
    for (const grant of [false, true]) {
      const button = element("button", grant ? copy("Autoriser", "Allow") : copy("Refuser", "Decline"));
      button.onclick = () => { setConsent(grant); dismiss(); };
      actions.append(button);
    }
    panel.append(title, body, details, actions);
    panel.addEventListener("click", event => event.stopPropagation());
    panel.addEventListener("keydown", event => {
      if (event.key === "Escape") { event.stopPropagation(); dismiss(); }
    });
    document.body.append(panel);
    if (trigger) panel.focus({preventScroll: true});
  }
  function mount() {
    if (!isProduction()) return;
    const button = element("button", copy("Paramètres PostHog", "PostHog settings"));
    button.id = "fr27-analytics-settings";
    button.onclick = event => { event.stopPropagation(); prompt(button); };
    const contact = document.getElementById("fr27-hud-contact-popover");
    (contact || document.body).append(button);
    document.addEventListener("fr27:locale", () => {
      localize(button);
      document.querySelectorAll("#fr27-analytics-consent *").forEach(localize);
    });
    if (readConsent() === "unknown") prompt();
    document.addEventListener("click", onClick);
    window.addEventListener("storage", event => {
      if (event.key && ![CONSENT_KEY, SCOPE_KEY].includes(event.key)) return;
      if (readConsent() !== "granted") reset();
      if (readConsent() !== "unknown") document.getElementById("fr27-analytics-consent")?.remove();
    });
    window.addEventListener("pagehide", event => {
      if (!event.persisted) { send("$pageleave"); reset(); }
    });
    pageview();
  }
  window.FR27Analytics = Object.freeze({track, pageview, setConsent, captureCampaign, consentStatus: readConsent, isProduction});
  if (document.prerendering) document.addEventListener("prerenderingchange", mount, {once: true});
  else if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount, {once: true});
  else mount();
})();
