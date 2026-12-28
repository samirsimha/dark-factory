import { add, el, fill, testid } from "./dom.js";
import * as format from "./format.js";
import { loading, metaLine, notFound, notice, quote, sourceLink, statusBadge } from "./parts.js";
import { reader } from "./reader.js";

function candidate(name, c, n) {
  return el("figure", {
    class: `citation candidate${c.selected ? " selected" : ""}`,
    ...testid(`candidate-${name}-${n}`, {
      "data-value": String(c.value), "data-provider": c.provider, "data-kind": c.kind ?? "",
      "data-url": c.url, "data-published-at": c.published_at ?? "", "data-selected": String(c.selected),
    }),
  },
  el("p", { class: "candidate-value" }, el("strong", {}, format.value(name, c.value)),
    c.selected ? el("span", { class: "badge chosen" }, "Selected") : null),
  quote(c.excerpt),
  el("figcaption", {}, sourceLink(c.url),
    metaLine(format.kind(c.kind), format.published(c.published_at), format.provider(c.provider),
      `Gathered ${format.when(c.retrieved_at)}`)));
}

export function evidenceScreen(main, ctx, domain) {
  const content = el("div", {}, loading("Loading the evidence…"));
  const problems = el("div");
  let first = true;
  const reads = reader(ctx, domain, (doc) => {
    fill(problems);
    if (!doc) { fill(content, notFound(domain)); return; }
    fill(content,
      doc.state === "building" ? notice("building", "Research in progress",
        "This shows the last finished run. Reload when it is done.") : null,
      doc.state === "failed" ? notice("failed", "The last research run failed",
        "This shows the evidence of the last run that finished.") : null,
      el("p", { class: "muted" },
        "Ranked by source authority (company sites and filings, then news, then aggregators), then by how recent they are."),
      format.FIELDS.map((name) => {
        const field = doc.fields[name];
        const candidates = field.candidates || [];
        return el("section", { class: "panel", id: name },
          el("div", { class: "section-head" }, el("h2", {}, format.LABELS[name]), statusBadge(field.status)),
          el("div", { class: "citations", ...testid(`evidence-${name}`) },
            candidates.length ? candidates.map((c, i) => candidate(name, c, i + 1))
              : el("p", { class: "muted", ...testid(`evidence-empty-${name}`) }, "No source read so far states this.")));
      }));
    if (first && location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
    first = false;
  }, () => {
    fill(problems, notice("failed", "The evidence could not be read", "Press Reload to try again.", { role: "alert" }));
    if (first) fill(content);
  });

  add(main, [
    el("p", { class: "eyebrow" }, "Evidence"),
    el("h1", { class: "domain" }, domain),
    el("div", { class: "actions" },
      el("a", { class: "button", href: `/dossiers/${encodeURIComponent(domain)}` }, "Back to the dossier"),
      el("button", { type: "button", onclick: () => reads.read() }, "Reload")),
    problems, content,
  ]);
  reads.read();
}
