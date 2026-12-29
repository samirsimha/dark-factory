import { add, announce, el, fill, testid } from "./dom.js";
import { call, errorText, research, refresh, session } from "./api.js";
import { notice } from "./parts.js";

export function authScreen(main, ctx, signup) {
  const next = new URLSearchParams(location.search).get("next");
  const local = next && next.startsWith("/") && !next.startsWith("//") && !next.startsWith("/\\");
  const target = local ? next : "/";
  const prefix = signup ? "signup" : "login";
  const input = (name, type, label, autocomplete, hint) => el("label", { class: "field-input" },
    el("span", {}, label),
    el("input", { type, name, autocomplete, ...testid(`${prefix}-${name}`) }),
    hint ? el("small", {}, hint) : null);
  const button = el("button", { type: "submit", class: "primary", ...testid(`${prefix}-submit`) },
    signup ? "Create account" : "Log in");
  const messages = el("div");
  const other = `${signup ? "/login" : "/signup"}${next ? `?next=${encodeURIComponent(next)}` : ""}`;
  const form = el("form", { class: "panel narrow", novalidate: true },
    input("email", "email", "Email", "email"),
    input("password", "password", "Password", signup ? "new-password" : "current-password",
      signup ? "At least 8 characters." : null),
    signup ? input("display-name", "text", "Display name", "name") : null,
    messages, button,
    el("p", { class: "muted" }, signup ? "Already have an account? " : "New here? ",
      el("a", { href: other }, signup ? "Log in" : "Sign up")));

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (button.disabled) return;
    button.disabled = true;
    fill(messages);
    ctx.signingIn(true);
    const value = (name) => form.elements.namedItem(name).value;
    const body = { email: value("email"), password: value("password") };
    if (signup) body.display_name = value("display-name");
    const answer = await call("POST", `/auth/${prefix}`, { body });
    if (!ctx.alive()) return;
    button.disabled = false;
    ctx.signingIn(false);
    if ((answer.status === 200 || answer.status === 201) && answer.body.token) {
      research.forget();
      refresh.forget();
      session.set(answer.body.token, answer.body.display_name);
      ctx.go(target);
      return;
    }
    const text = answer.status >= 400 && answer.status < 500 ? errorText(answer)
      : "We could not reach the service. Please try again.";
    add(messages, notice("refused", signup ? "Account not created" : "Not signed in", text,
      { ...testid("auth-error"), role: "alert" }));
    announce(text);
  });

  add(main, [el("h1", {}, signup ? "Create your account" : "Log in"), form]);
}
