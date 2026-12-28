// Pieces shared by several screens.
import { el, testid } from "./dom.js";
import * as format from "./format.js";

const STATUS_WORDS = { known: "Known", contested: "Contested", unknown: "Unknown" };

export const statusBadge = (status) =>
  el("span", { class: `badge status-${status}` }, STATUS_WORDS[status] || status);

export function sourceLink(url) {
  const attrs = format.isWeb(url) ? { href: url, rel: "noopener noreferrer", target: "_blank" } : {};
  return el("a", { ...attrs, class: "source", title: url }, format.site(url));
}

export const quote = (text) =>
  el("blockquote", { class: /^["“'‘«]/.test(text) ? "has-marks" : null }, text);

export const metaLine = (...items) =>
  el("p", { class: "meta" }, items.filter(Boolean).map((text) => el("span", {}, text)));

export function notice(tone, title, text, attrs = {}) {
  return el("div", { class: `notice notice-${tone}`, ...attrs },
    el("strong", {}, title), text ? el("p", {}, text) : null);
}

export const loading = (text) => el("p", { class: "loading", role: "status" }, text);

export function notFound(domainText) {
  return el("section", { class: "panel empty", ...testid("dossier-not-found") },
    el("h2", {}, "No dossier here"),
    el("p", {}, `There is no dossier for “${domainText}”.`),
    el("p", {}, el("a", { href: "/" }, "Research a domain from the dossier list")));
}

export const signInAgain = () =>
  el("p", {}, "Your session ended. ",
    el("a", { href: `/login?next=${encodeURIComponent(location.pathname)}` }, "Sign in again"), ".");
