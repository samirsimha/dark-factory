// Routing, the header and the life of a screen.
import { add, el, fill, testid } from "./dom.js";
import { research, refresh, session } from "./api.js";
import { normaliseDomain } from "./format.js";
import { notFound } from "./parts.js";
import { authScreen } from "./screen-auth.js";
import { listScreen } from "./screen-list.js";
import { dossierScreen } from "./screen-dossier.js";
import { evidenceScreen } from "./screen-evidence.js";
import { contestedScreen } from "./screen-contested.js";

let generation = 0;
let leaving = [];
let shownPath = "";

function decode(text) {
  try { return decodeURIComponent(text); } catch { return text; }
}

function route(path) {
  if (path === "/") return { title: "Dossiers", nav: "/", screen: listScreen };
  if (path === "/contested") return { title: "Contested fields", nav: "/contested", screen: contestedScreen };
  if (path === "/login") return { title: "Log in", open: true, screen: (m, c) => authScreen(m, c, false) };
  if (path === "/signup") return { title: "Sign up", open: true, screen: (m, c) => authScreen(m, c, true) };
  const match = /^\/dossiers\/([^/]+)(\/evidence)?\/?$/.exec(path);
  if (!match) return null;
  const domain = normaliseDomain(decode(match[1]));
  if (!domain) {
    return { title: "Not found", screen: (m) => add(m, [el("h1", {}, "Not found"), notFound(decode(match[1]))]) };
  }
  const screen = match[2] ? evidenceScreen : dossierScreen;
  return { title: domain, screen: (m, c) => screen(m, c, domain) };
}

function header(active, signingIn = false) {
  const s = session.get();
  const link = (href, text) => el("a", { href, "aria-current": href === active ? "page" : null }, text);
  fill(document.getElementById("top"),
    el("a", { class: "brand", href: "/" }, "Dossier"),
    el("nav", { "aria-label": "Main" }, link("/", "Dossiers"), link("/contested", "Contested")),
    el("div", { class: "account" }, signingIn ? [] : s ? [
      el("span", { class: "who", ...testid("current-user") }, `Signed in as ${s.name}`),
      el("button", {
        type: "button", ...testid("logout-button"),
        onclick: () => { session.clear(); research.forget(); refresh.forget(); go("/login"); },
      }, "Log out"),
    ] : [el("a", { href: "/login" }, "Log in"), el("a", { href: "/signup" }, "Sign up")]));
}

function render({ focus = false } = {}) {
  for (const stop of leaving) stop();
  leaving = [];
  const mine = ++generation;
  shownPath = location.pathname;
  const found = route(location.pathname);
  if (found && !found.open && !session.get()) {
    history.replaceState(null, "", `/login?next=${encodeURIComponent(location.pathname)}`);
    render({ focus });
    return;
  }
  header(found?.nav);
  const main = document.getElementById("main");
  fill(main);
  document.title = `${found ? found.title : "Not found"} · Dossier`;
  const ctx = {
    alive: () => mine === generation,
    go,
    expired() { session.clear(); render(); },
    onLeave: (stop) => leaving.push(stop),
    // while a sign-in is being sent, the header names nobody: the old session may be dead
    signingIn: (busy) => header(found?.nav, busy),
  };
  if (found) found.screen(main, ctx);
  else add(main, el("div", { class: "panel empty" }, el("h1", {}, "Page not found"), el("a", { href: "/" }, "Go to the dossiers")));
  if (focus) { main.focus(); window.scrollTo(0, 0); }
}

function go(to) {
  history.pushState(null, "", to);
  render({ focus: true });
}

document.addEventListener("click", (event) => {
  const link = event.target.closest?.("a[href]");
  if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey
    || event.shiftKey || event.altKey || link.target) return;
  const href = link.getAttribute("href");
  if (!href.startsWith("/") || href.startsWith("//")) return;
  event.preventDefault();
  go(href);
});
// a change of #fragment alone (the skip link) keeps the screen
window.addEventListener("popstate", () => { if (location.pathname !== shownPath) render({ focus: true }); });
render();
