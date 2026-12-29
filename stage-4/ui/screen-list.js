import { add, announce, el, fill, testid } from "./dom.js";
import { listAll, research } from "./api.js";
import * as format from "./format.js";
import { loading, notice, signInAgain } from "./parts.js";

let lastDomain = "";   // kept while the page lives, so an uncertain request can be retried

export function listScreen(main, ctx) {
  const domain = el("input", {
    type: "text", name: "domain", inputmode: "url", autocapitalize: "none", spellcheck: "false",
    placeholder: "example.com", ...testid("research-domain"),
  });
  domain.value = lastDomain;
  const submit = el("button", { type: "submit", class: "primary", ...testid("research-submit") }, "Research");
  const messages = el("div");
  const form = el("form", { class: "panel research" },
    el("label", { class: "field-input grow" }, el("span", {}, "Company domain to research"), domain),
    submit, messages);

  function showOutcome(raw) {
    const outcome = research.outcome(raw);
    const busy = Boolean(research.running(raw));
    submit.disabled = busy;
    submit.textContent = busy ? "Sending…" : "Research";
    fill(messages,
      outcome.uncertain ? notice("uncertain", "Outcome unknown",
        "We got no answer, so your request may have gone through. Press Research again: trying again is safe.",
        testid("research-uncertain", { role: "status" })) : null,
      outcome.error ? notice("refused", "Request refused", outcome.error,
        testid("research-error", { role: "alert" })) : null,
      outcome.signedOut ? signInAgain() : null);
  }

  domain.addEventListener("input", () => {
    lastDomain = domain.value;
    showOutcome(domain.value);
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const raw = domain.value;
    lastDomain = raw;
    if (research.running(raw)) return;
    const running = research.send(raw);
    showOutcome(raw);
    const result = await running;
    if (!ctx.alive() || domain.value !== raw) return;
    if (result.ok) {
      lastDomain = "";
      ctx.go(`/dossiers/${encodeURIComponent(result.body.domain)}`);
      return;
    }
    showOutcome(raw);
    announce(result.error || "The outcome of the research request is unknown.");
  });
  if (lastDomain) {
    showOutcome(lastDomain);
    research.running(lastDomain)?.then(() => ctx.alive() && showOutcome(domain.value));
  }

  const search = el("input", { type: "search", name: "q", autocomplete: "off", ...testid("dossier-search") });
  const results = el("div", {}, loading("Loading dossiers…"));
  let started = 0;
  let applied = 0;
  async function read() {
    const seq = ++started;
    const q = search.value;
    const { answer, dossiers } = await listAll(q);
    if (!ctx.alive() || seq < applied) return;
    if (answer.status === 401) { ctx.expired(); return; }
    if (!dossiers) {
      if (seq === started) {
        fill(results, notice("failed", "The list could not be loaded", null, { role: "alert" }),
          el("button", { type: "button", onclick: read }, "Try again"));
      }
      return;
    }
    applied = seq;
    if (!dossiers.length) {
      fill(results, el("div", { class: "panel empty", ...testid("empty-dossiers") },
        el("h3", {}, q ? "No dossier matches" : "No dossiers yet"),
        el("p", {}, q ? "Try part of a domain or a legal name." : "Research a company domain to create the first one.")));
    } else {
      fill(results, el("div", { class: "rows", ...testid("dossier-list") }, dossiers.map((d) =>
        el("a", {
          class: "row", href: `/dossiers/${encodeURIComponent(d.domain)}`,
          ...testid(`dossier-item-${d.domain}`, { "data-state": d.state }),
        },
        el("span", { class: "row-main" },
          el("strong", {}, d.legal_name ?? d.domain),
          el("span", { class: "muted" }, d.domain)),
        el("span", { class: `badge state-${d.state}` }, d.state),
        el("span", { class: "muted row-side" },
          d.researched_at ? `Researched ${format.when(d.researched_at)}` : "Not researched yet")))));
    }
    announce(`${dossiers.length} dossiers shown`);
  }
  search.addEventListener("input", read);

  add(main, [
    el("h1", {}, "Company dossiers"),
    el("p", { class: "lede" }, "What the sources say about a company, where each value came from, and where they disagree."),
    form,
    el("section", {}, el("h2", {}, "Dossiers"),
      el("label", { class: "field-input" }, el("span", {}, "Search by domain or legal name"), search),
      results),
  ]);
  read();
}
