// API values written for people.
export const FIELDS = ["legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total"];

export const LABELS = {
  legal_name: "Legal name", hq_city: "Headquarters", ceo: "Chief executive",
  founded_year: "Founded", headcount_range: "Headcount", funding_total: "Total funding",
};

export const TITLES = { cfo: "Chief financial officer", coo: "Chief operating officer", cto: "Chief technology officer" };

const KINDS = { own: "Company site", filing: "Registry filing", news: "News report", aggregator: "Data aggregator" };
const PROVIDERS = { nimble: "Nimble", tavily: "Tavily", kernel: "Kernel", browserbase: "Browserbase" };
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
  "September", "October", "November", "December"];
const number = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 3 });

export function money(value) {
  for (const [size, word] of [[1e12, "trillion"], [1e9, "billion"], [1e6, "million"]]) {
    // the short form only when it loses nothing
    if (value >= size && value % (size / 1000) === 0) return `$${number.format(value / size)} ${word}`;
  }
  return `$${number.format(value)}`;
}

export function value(field, v) {
  if (field === "funding_total") return money(v);
  if (field === "headcount_range") {
    return `${String(v).replace(/\d+/g, (n) => number.format(Number(n)))} people`;
  }
  return String(v);
}

export function when(timestamp) {
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return String(timestamp);
  const two = (n) => String(n).padStart(2, "0");
  return `${date.getUTCDate()} ${MONTHS[date.getUTCMonth()]} ${date.getUTCFullYear()} `
    + `${two(date.getUTCHours())}:${two(date.getUTCMinutes())} UTC`;
}

export const kind = (k) => KINDS[k] || "Page type not recorded";
export const published = (p) => (p ? `Published ${when(p)}` : "No publication date");
export const provider = (p) => `Read through ${PROVIDERS[p] || p}`;
export const units = (n) => `${number.format(n)} research ${n === 1 ? "unit" : "units"} used`;
export const isWeb = (url) => /^https?:\/\//i.test(url);

export function site(url) {
  try { return new URL(url).hostname || url; } catch { return url; }
}

/** The API's domain normalisation; null when the text is not a domain. */
export function normaliseDomain(raw) {
  let d = raw.trim().replace(/[A-Z]/g, (c) => c.toLowerCase());
  if (d.endsWith(".")) d = d.slice(0, -1);
  if (d.startsWith("www.")) d = d.slice(4);
  const labels = d.split(".");
  const ok = d.length <= 253 && labels.length >= 2
    && labels.every((l) => l.length <= 63 && /^[a-z0-9]([a-z0-9-]*[a-z0-9])?$/.test(l));
  return ok ? d : null;
}
