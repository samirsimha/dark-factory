import { add, announce, el, fill, testid } from "./dom.js";
import { getDossier, listAll } from "./api.js";
import * as format from "./format.js";
import { loading, notice, statusBadge } from "./parts.js";

const AT_ONCE = 6;

function row(doc, name) {
  const field = doc.fields[name];
  const values = [...new Set(field.candidates.map((c) => c.value))];
  return el("a", {
    class: "row contested", href: `/dossiers/${encodeURIComponent(doc.domain)}/evidence`,
    ...testid(`contested-item-${doc.domain}-${name}`, { "data-value": String(field.value) }),
  },
  el("span", { class: "row-main" },
    el("strong", {}, `${format.LABELS[name]} `, el("code", {}, name)),
    el("span", { class: "muted" }, doc.domain)),
  statusBadge("contested"),
  el("span", { class: "values" }, values.map((v, i) =>
    el("span", {}, i ? "Also " : "Selected ", el("b", {}, format.value(name, v)), " "))));
}

export function contestedScreen(main, ctx) {
  const content = el("div", {}, loading("Looking for disagreements…"));

  async function read() {
    const { answer, dossiers } = await listAll("");
    if (!ctx.alive()) return;
    if (answer.status === 401) { ctx.expired(); return; }
    if (!dossiers) {
      fill(content, notice("failed", "The dossiers could not be loaded", null, { role: "alert" }),
        el("button", { type: "button", onclick: read }, "Try again"));
      return;
    }
    const docs = new Array(dossiers.length);
    let next = 0;
    let missed = 0;
    await Promise.all(Array.from({ length: AT_ONCE }, async () => {
      while (next < dossiers.length && ctx.alive()) {
        const i = next++;
        let got = await getDossier(dossiers[i].domain);
        if (got.status !== 200) got = await getDossier(dossiers[i].domain);
        if (got.status === 200) docs[i] = got.body;
        else missed += 1;
      }
    }));
    if (!ctx.alive()) return;
    const items = [];
    for (const doc of docs.filter(Boolean)) {
      for (const name of format.FIELDS) {
        if (doc.fields[name].status === "contested") items.push(row(doc, name));
      }
    }
    fill(content,
      missed ? notice("failed", "Some dossiers could not be read",
        `${missed} of ${dossiers.length} are missing from this list. Reload the page to try again.`, { role: "alert" }) : null,
      items.length ? el("div", { class: "rows", ...testid("contested-list") }, items)
        : missed ? null : el("div", { class: "panel empty", ...testid("empty-contested") },
          el("h2", {}, "Nothing is contested"),
          el("p", {}, "Every field with evidence has one agreed value.")));
    announce(`${items.length} contested fields`);
  }

  add(main, [
    el("h1", {}, "Contested fields"),
    el("p", { class: "lede" }, "Fields where sources report different values. Open one to compare the evidence."),
    content,
  ]);
  read();
}
