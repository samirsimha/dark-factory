import { add, announce, el, fill, testid } from "./dom.js";
import { refresh } from "./api.js";
import * as format from "./format.js";
import { loading, metaLine, notFound, notice, quote, signInAgain, sourceLink, statusBadge } from "./parts.js";
import { reader } from "./reader.js";

const POLL_MS = 1500;

function sourced(attrs, c, known) {
  return el("figure", { class: "citation", ...attrs },
    quote(c.excerpt),
    el("figcaption", {}, sourceLink(c.url),
      metaLine(known && format.kind(known.kind), known && format.published(known.published_at),
        format.provider(c.provider))));
}

function citation(field, c, n, candidates) {
  const known = candidates.find((k) => k.url === c.url && k.excerpt === c.excerpt && k.provider === c.provider);
  return sourced(testid(`citation-${field}-${n}`, { "data-provider": c.provider }), c, known);
}

// One person per title. These carry no test id: the screens' ids name the six fields only.
function executiveCard(member, candidates) {
  const ofTitle = candidates.filter((c) => c.title === member.title);
  const others = [...new Set(ofTitle.filter((c) => c.value !== member.name).map((c) => c.value))];
  const status = others.length ? "contested" : "known";
  return el("article", { class: `panel field field-${status}` },
    el("div", { class: "field-head" },
      el("h3", {}, format.TITLES[member.title] || member.title),
      el("p", { class: "value" }, member.name),
      statusBadge(status),
      others.length ? el("p", { class: "disagree" }, `Sources disagree. Also reported: ${others.join("; ")}.`) : null),
    el("div", { class: "citations" },
      ofTitle.filter((c) => c.value === member.name).map((c) => sourced({}, c, c))));
}

function executives(field, building) {
  const members = field?.value || [];
  return el("section", { class: "executives", "aria-labelledby": "executives-heading" },
    el("h2", { id: "executives-heading" }, "Executives"),
    members.length
      ? members.map((m) => executiveCard(m, field.candidates || []))
      : el("p", { class: "muted" }, building ? "Researching…" : "No chief financial, operating or technology officer was found."));
}

// One card per confirmed investor, with no test id, as for executives.
function investorCard(name, candidates) {
  return el("article", { class: "panel field field-known" },
    el("div", { class: "field-head" },
      el("h3", {}, "Investor"),
      el("p", { class: "value" }, name),
      statusBadge("known")),
    el("div", { class: "citations" },
      candidates.filter((c) => c.value === name).map((c) => sourced({}, c, c))));
}

function investors(field, building) {
  const members = field?.value || [];
  return el("section", { class: "investors", "aria-labelledby": "investors-heading" },
    el("h2", { id: "investors-heading" }, "Investors"),
    members.length
      ? members.map((name) => investorCard(name, field.candidates || []))
      : el("p", { class: "muted" }, building ? "Researching…" : "No investor is confirmed by the company, a filing or two independent sources."));
}

function fieldCard(domain, name, field, building) {
  const candidates = field.candidates || [];
  const others = [...new Set(candidates.filter((c) => c.value !== field.value).map((c) => c.value))];
  return el("article", { class: `panel field field-${field.status}`, ...testid(`field-${name}`, { "data-status": field.status }) },
    el("div", { class: "field-head" },
      el("h3", {}, format.LABELS[name]),
      field.value === null
        ? el("p", { class: "value none" }, building ? "Researching…" : "Not found")
        : el("p", { class: "value", ...testid(`field-value-${name}`, { "data-value": String(field.value) }) },
          format.value(name, field.value)),
      statusBadge(field.status),
      field.status === "contested" ? el("p", { class: "disagree", ...testid(`field-contested-${name}`) },
        `Sources disagree. Also reported: ${others.map((v) => format.value(name, v)).join("; ")}. `,
        el("a", { href: `/dossiers/${encodeURIComponent(domain)}/evidence#${name}` }, "Compare the evidence")) : null),
    el("div", { class: "citations", ...testid(`field-citations-${name}`) },
      field.citations.map((c, i) => citation(name, c, i + 1, candidates))),
    field.citations.length || building ? null : el("p", { class: "muted no-source" }, "No source read so far states this."));
}

export function dossierScreen(main, ctx, domain) {
  let doc;            // undefined: not read yet; null: no dossier
  let shown = "";
  let timer = null;
  let finished = false;   // a run this screen was waiting on has just succeeded
  const head = el("div", { class: "dossier-head" });
  const problems = el("div");
  const writes = el("div");
  const content = el("div", {}, loading("Loading the dossier…"));
  const refreshButton = el("button", { type: "button", class: "primary", ...testid("dossier-refresh") }, "Refresh research");
  const reloadButton = el("button", { type: "button", ...testid("dossier-reload") }, "Reload");
  const actions = el("div", { class: "actions" }, refreshButton, reloadButton,
    el("a", { class: "button", href: `/dossiers/${encodeURIComponent(domain)}/evidence`, ...testid("dossier-evidence-link") },
      "All evidence"));

  const reads = reader(ctx, domain, apply, () => {
    fill(problems, notice("failed", "The dossier could not be read", "Press Reload to try again.", { role: "alert" }));
    if (doc === undefined) fill(content);
  });

  function poll() {
    const building = doc?.state === "building";
    if (building && !timer) timer = setInterval(() => reads.read(), POLL_MS);
    if (!building && timer) { clearInterval(timer); timer = null; }
  }
  ctx.onLeave(() => clearInterval(timer));

  function apply(next) {
    const before = doc?.state;
    doc = next;
    fill(problems);
    poll();
    if (doc?.state === "building") finished = false;
    else if (before === "building" && doc?.state === "ready") finished = true;
    const now = JSON.stringify(doc);
    if (now === shown) return;
    shown = now;
    render();
    if (doc && before && before !== doc.state) {
      announce(doc.state === "ready" ? "Research finished" : doc.state === "failed" ? "Research failed" : "Research started");
    }
  }

  function render() {
    refreshButton.hidden = !doc;
    if (!doc) {
      fill(head);
      fill(content, notFound(domain));
      return;
    }
    const building = doc.state === "building";
    fill(head,
      el("span", { class: `badge state-${doc.state}`, ...testid("dossier-state") }, doc.state),
      el("span", { ...testid("dossier-spent", { "data-units": String(doc.spent_units) }) }, format.units(doc.spent_units)),
      doc.researched_at ? el("span", { ...testid("dossier-researched-at") },
        `Last researched ${format.when(doc.researched_at)}`) : null);
    const list = format.FIELDS.map((name) => doc.fields[name]);
    const count = (status) => list.filter((f) => f.status === status).length;
    fill(content,
      finished ? notice("success", "Research finished", "The values below are up to date.") : null,
      building ? notice("building", "Research in progress",
        doc.researched_at ? "The values below are from the last finished run. This page updates by itself."
          : "Sources are being read. This page updates by itself.") : null,
      doc.state === "failed" ? notice("failed", "Research failed",
        doc.researched_at ? "The last run could not reach any source. The values below are from the run before."
          : "The last run could not reach any source. Refresh to try again.") : null,
      el("p", { class: "summary" }, `${count("known")} known · ${count("contested")} contested · ${count("unknown")} unknown`),
      format.FIELDS.map((name) => fieldCard(domain, name, doc.fields[name], building)),
      executives(doc.fields.executives, building),
      investors(doc.fields.investors, building));
  }

  function showWrite() {
    const outcome = refresh.outcome(domain);
    const busy = Boolean(refresh.running(domain));
    refreshButton.disabled = busy;
    refreshButton.textContent = busy ? "Sending…" : "Refresh research";
    fill(writes,
      outcome.uncertain ? notice("uncertain", "Outcome unknown",
        "We got no answer, so the refresh may have started. Press Refresh research again: trying again is safe.",
        testid("refresh-uncertain", { role: "status" })) : null,
      outcome.error ? notice("refused", "Refresh refused", outcome.error,
        testid("refresh-error", { role: "alert" })) : null,
      outcome.signedOut ? signInAgain() : null);
  }

  async function settle(running) {
    showWrite();
    const result = await running;
    if (!ctx.alive()) return;
    showWrite();
    if (!result.ok) {
      announce(result.error || "The outcome of the refresh is unknown.");
      return;
    }
    reads.discard();            // anything asked before this answer is out of date
    announce("Refresh accepted");
    if (doc) apply({ ...doc, state: "building" });
    reads.read();
  }

  refreshButton.addEventListener("click", () => {
    if (!refresh.running(domain)) settle(refresh.send(domain));
  });
  reloadButton.addEventListener("click", () => reads.read());

  add(main, [
    el("p", { class: "eyebrow" }, "Dossier"),
    el("h1", { class: "domain", ...testid("dossier-domain") }, domain),
    head, actions, writes, problems, content,
  ]);
  if (refresh.running(domain)) settle(refresh.running(domain));
  else showWrite();
  reads.read();
}
