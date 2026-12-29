"""Support engine (spec Appendix A): pure functions, no I/O.

parse_page(text) -> (header_lines, prose)
split_sentences(prose) -> [sentence]
supported_values(sentence, domain) -> [(field, value)]
supports(excerpt, field, value, domain) -> bool
page_evidence(text, domain) -> [(field, value, excerpt)]  (prose sentences only)
"""
import re
import unicodedata
from decimal import Decimal

FIELDS = ["legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total"]

STATEMENT_PHRASES = {
    "legal_name": ["legal name", "registered name", "registered as", "registered company",
                   "legal entity", "name of record"],
    "hq_city": ["headquartered in", "headquarters in", "head office in", "based in",
                "registered office in", "registered seat in"],
    "ceo": ["chief executive officer", "chief executive", "CEO"],
    "founded_year": ["founded", "founding", "established", "incorporated"],
    "headcount_range": ["employs", "employees", "staff", "people", "headcount", "workforce"],
    "funding_total": ["raised", "funding", "invested", "investment"],
}
# stage 3 executives, in the order they are listed
TITLE_PHRASES = {
    "cfo": ["chief financial officer", "CFO"],
    "coo": ["chief operating officer", "COO"],
    "cto": ["chief technology officer", "CTO"],
}
# stage 4 investors
INVESTOR_PHRASES = ["investor", "investors", "led by", "backed by", "participated"]
INVESTOR_ENDINGS = {"Ventures", "Capital", "Partners", "Fund", "Investments", "Holdings", "Equity"}
NEGATING_PHRASES = ["in talks to", "plans to", "planning to", "wants to", "expects to",
                    "hopes to", "aims to", "seeking", "could", "would", "might", "reportedly",
                    "rumoured", "former", "formerly", "will become", "not"]

LEGAL_SUFFIXES = ["Inc.", "Corp.", "LLC", "LLP", "L.P.", "Ltd", "Limited", "Pty Ltd", "plc",
                  "PLC", "GmbH", "AG", "KG", "SE", "AS", "A/S", "ASA", "AB", "Oy", "Oyj",
                  "B.V.", "N.V.", "S.A.", "S.A.S.", "S.L.", "S.r.l.", "S.p.A.", "s.r.o.",
                  "a.s.", "K.K."]
_PERIOD_SUFFIXES = [s for s in LEGAL_SUFFIXES if s.endswith(".")]

HEADCOUNT_RANGES = [(1, 10, "1-10"), (11, 50, "11-50"), (51, 200, "51-200"),
                    (201, 500, "201-500"), (501, 1000, "501-1000"),
                    (1001, 5000, "1001-5000"), (5001, 10000, "5001-10000")]

_WS = re.compile(r"\s+")
_ALNUM_BEFORE = r"(?<![^\W_])"
_ALNUM_AFTER = r"(?![^\W_])"
_WORD = re.compile(r"(?:[^\W_]|[̀-ͯ])+")


def collapse(text):
    return _WS.sub(" ", text)


def _is_alnum(ch):
    return ch.isalnum()


def is_cap_word(run):
    """Uppercase letter followed by one or more lowercase letters."""
    if len(run) < 2 or unicodedata.category(run[0]) != "Lu":
        return False
    return all(unicodedata.category(c) == "Ll" or unicodedata.category(c).startswith("M")
               for c in run[1:]) and any(unicodedata.category(c) == "Ll" for c in run[1:])


def is_upper_word(run):
    return len(run) >= 2 and all(unicodedata.category(c) == "Lu" for c in run)


# ---------------------------------------------------------------- pages

def _is_header_line(line):
    i = line.find(":")
    if i <= 0:
        return False
    name = line[:i]
    return all(is_cap_word(p) for p in name.split("-"))


def _lines(text):
    return re.split(r"\r\n|\r|\n", text)


def parse_page(text):
    """Return (header_lines, prose). The header runs to the first empty line."""
    lines = _lines(text)
    if not lines or not _is_header_line(lines[0]):
        return [], text
    header = []
    i = 0
    while i < len(lines) and lines[i] != "":
        header.append(lines[i])
        i += 1
    prose = "\n".join(lines[i + 1:]) if i < len(lines) else ""
    return header, prose


# ---------------------------------------------------------------- sentences

_END = re.compile(r"[.!?][\"”’)]*(?=\s)")


def _period_suffix_ends_at(line, i):
    """True when the '.' at index i ends a legal-form suffix written as a whole word."""
    for suf in _PERIOD_SUFFIXES:
        start = i + 1 - len(suf)
        if start < 0 or line[start:i + 1] != suf:
            continue
        if start > 0 and _is_alnum(line[start - 1]):
            continue
        return True
    return False


def split_sentences(prose):
    out = []
    for line in _lines(prose):
        start = 0
        for m in _END.finditer(line):
            if line[m.start()] == "." and _period_suffix_ends_at(line, m.start()):
                continue
            out.append(line[start:m.end()])
            start = m.end()
        out.append(line[start:])
    return [s.strip() for s in out if s.strip()]


# ---------------------------------------------------------------- matching

def _phrase_re(phrase):
    return re.compile(_ALNUM_BEFORE + re.escape(phrase).replace("\\ ", " ") + _ALNUM_AFTER,
                      re.IGNORECASE)


_PHRASE_CACHE = {}


def _pre(phrase):
    r = _PHRASE_CACHE.get(phrase)
    if r is None:
        r = _PHRASE_CACHE[phrase] = _phrase_re(phrase)
    return r


def company_name(domain):
    return domain.split(".")[0].replace("-", " ")


def _name_matches(s, domain):
    return list(_pre(company_name(domain)).finditer(s))


def _names_company(s, domain):
    return bool(_pre(domain).search(s)) or bool(_name_matches(s, domain))


def _has_any(s, phrases):
    return any(_pre(p).search(s) for p in phrases)


# ---------------------------------------------------------------- numbers

_NUM_RUN = re.compile(r"[0-9]+(?:[,.][0-9]+)*")
_NUM_OK = re.compile(r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?")

_NUM = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?(?![,.]?[0-9])"
_AMOUNT1 = re.compile(
    _ALNUM_BEFORE + r"(?:US\$|\$|USD) ?(?P<n>" + _NUM + r")"
    r"(?P<s>mn|bn|k|m| thousand| million| billion)?" + _ALNUM_AFTER, re.IGNORECASE)
_AMOUNT2 = re.compile(
    _ALNUM_BEFORE + r"(?<![0-9][,.])(?P<n>" + _NUM + r")(?P<s> thousand| million| billion)?"
    r" (?:US )?dollars" + _ALNUM_AFTER, re.IGNORECASE)
_SCALES = {"k": 1000, "thousand": 1000, "m": 10 ** 6, "mn": 10 ** 6, "million": 10 ** 6,
           "bn": 10 ** 9, "billion": 10 ** 9}


def _amounts(s):
    """-> list of (start, end, value or None)."""
    out = []
    for rx in (_AMOUNT1, _AMOUNT2):
        for m in rx.finditer(s):
            scale = (m.group("s") or "").strip().lower()
            v = Decimal(m.group("n").replace(",", "")) * _SCALES.get(scale, 1)
            out.append((m.start(), m.end(), int(v) if v == v.to_integral_value() else None))
    return out


def _numbers(s, amounts):
    """Plain numbers not part of an amount: (start, end, text)."""
    out = []
    for m in _NUM_RUN.finditer(s):
        a, b = m.span()
        if not _NUM_OK.fullmatch(m.group()):
            continue
        if (a > 0 and s[a - 1].isalpha()) or (b < len(s) and s[b].isalpha()):
            continue
        if any(a < e and b > st for st, e, _ in amounts):
            continue
        out.append((a, b, m.group()))
    return out


def headcount_bucket(n):
    for lo, hi, label in HEADCOUNT_RANGES:
        if lo <= n <= hi:
            return label
    return "10001+" if n > 10000 else None


# ---------------------------------------------------------------- field values

def _legal_values(s, domain):
    vals = []
    starts = _name_matches(s, domain) + list(_pre(domain).finditer(s))
    for m in starts:
        pos = m.end()
        end = None
        while True:
            cands = []
            for sep in (", ", " "):
                if s.startswith(sep, pos):
                    q = pos + len(sep)
                    for suf in LEGAL_SUFFIXES:
                        e = q + len(suf)
                        if s.startswith(suf, q) and not (e < len(s) and _is_alnum(s[e])):
                            cands.append(e)
            if cands:
                end = min(cands)
                break
            if s.startswith(" ", pos):
                w = _WORD.match(s, pos + 1)
                if w and (is_cap_word(w.group()) or is_upper_word(w.group())):
                    pos = w.end()
                    continue
            break
        if end is not None:
            vals.append(s[m.start():end])
    return vals


def _city_values(s):
    vals = []
    seen = set()
    for p in STATEMENT_PHRASES["hq_city"]:
        for m in _pre(p).finditer(s):
            e = m.end()
            if e in seen or not s.startswith(" ", e):
                continue
            last = m.group().split(" ")[-1]
            if is_cap_word(last):  # the run would extend back into the phrase: not a place name
                continue
            w = _WORD.match(s, e + 1)
            if not w or not is_cap_word(w.group()):
                continue
            seen.add(e)
            end = w.end()
            while end < len(s) and s[end] in " -":
                w2 = _WORD.match(s, end + 1)
                if w2 and is_cap_word(w2.group()):
                    end = w2.end()
                else:
                    break
            vals.append(s[e + 1:end])
    return vals


def _person_values(s, domain, phrases):
    """Person names (A.4) in a sentence, the company's name and `phrases` taken out."""
    removed = [m.span() for m in _name_matches(s, domain)]
    for p in phrases:
        removed += [m.span() for m in _pre(p).finditer(s)]
    toks = [(m.start(), m.end(), m.group()) for m in _WORD.finditer(s)
            if not any(a <= m.start() and m.end() <= b for a, b in removed)]
    vals, run = [], []

    def flush():
        if 2 <= len(run) <= 3:
            vals.append(s[run[0][0]:run[-1][1]])
        run.clear()

    for t in toks:
        if not is_cap_word(t[2]):
            flush()
            continue
        if run and s[run[-1][1]:t[0]] != " ":
            flush()
        run.append(t)
    flush()
    return vals


def _field_values(field, s, domain):
    if field == "legal_name":
        return _legal_values(s, domain)
    if field == "hq_city":
        return _city_values(s)
    if field == "ceo":
        return _person_values(s, domain, STATEMENT_PHRASES["ceo"])
    amounts = _amounts(s)
    if field == "funding_total":
        return [v for _, _, v in amounts if v is not None]
    nums = _numbers(s, amounts)
    if field == "founded_year":
        return [int(t) for _, _, t in nums if re.fullmatch(r"[0-9]{4}", t) and 1800 <= int(t) <= 2099]
    if field == "headcount_range":
        out = []
        for _, _, t in nums:
            if "." in t:
                continue
            n = int(t.replace(",", ""))
            if n >= 1:
                out.append(headcount_bucket(n))
        return out
    return []


def supported_values(sentence, domain):
    s = collapse(sentence).strip()
    if len(split_sentences(s)) != 1:
        return []
    if not _names_company(s, domain) or _has_any(s, NEGATING_PHRASES):
        return []
    out = []
    for f in FIELDS:
        if not _has_any(s, STATEMENT_PHRASES[f]):
            continue
        vals = _field_values(f, s, domain)
        if vals and all(v == vals[0] for v in vals):
            out.append((f, vals[0]))
    return out


def title_values(sentence, domain):
    """[(title, name)] for the executive titles of stage 3, by the rules for `ceo`."""
    s = collapse(sentence).strip()
    if len(split_sentences(s)) != 1:
        return []
    if not _names_company(s, domain) or _has_any(s, NEGATING_PHRASES):
        return []
    out = []
    for title, phrases in TITLE_PHRASES.items():
        if not _has_any(s, phrases):
            continue
        vals = _person_values(s, domain, phrases)
        if vals and all(v == vals[0] for v in vals):
            out.append((title, vals[0]))
    return out


def investor_names(sentence, domain):
    """The investor names a sentence supports (stage 4), in the order it writes them."""
    s = collapse(sentence).strip()
    if len(split_sentences(s)) != 1:
        return []
    if (not _names_company(s, domain) or _has_any(s, NEGATING_PHRASES)
            or not _has_any(s, INVESTOR_PHRASES)):
        return []
    removed = [m.span() for m in _name_matches(s, domain)]
    for p in INVESTOR_PHRASES:
        removed += [m.span() for m in _pre(p).finditer(s)]
    runs = []   # maximal runs of capitalised words joined by single spaces: [start, end, words]
    for m in _WORD.finditer(s):
        if not is_cap_word(m.group()) or any(a <= m.start() and m.end() <= b for a, b in removed):
            continue
        if runs and s[runs[-1][1]:m.start()] == " ":
            runs[-1][1] = m.end()
            runs[-1][2].append(m.group())
        else:
            runs.append([m.start(), m.end(), [m.group()]])
    after = set()
    if _amounts(s):
        after = {m.end() + 1 for p in ("led by", "backed by") for m in _pre(p).finditer(s)
                 if s.startswith(" ", m.end())}
    names = [s[a:b] for a, b, words in runs
             if a in after or (len(words) >= 2 and words[-1] in INVESTOR_ENDINGS)]
    return list(dict.fromkeys(names))


def supports(excerpt, field, value, domain):
    if isinstance(value, bool):
        return False
    for f, v in supported_values(collapse(excerpt).strip(), domain):
        if f == field and type(v) is type(value) and v == value:
            return True
    return False


def title_evidence(text, domain, max_len=500):
    """Every (title, name, excerpt) a sentence of the page's prose supports."""
    return _evidence(text, domain, max_len, title_values)


def investor_evidence(text, domain, max_len=500):
    """Every (name, excerpt) of an investor a sentence of the page's prose supports."""
    return [(name, ex) for _, name, ex in _evidence(
        text, domain, max_len, lambda s, d: [(None, n) for n in investor_names(s, d)])]


def page_evidence(text, domain, max_len=500):
    """Every (field, value, excerpt) a sentence of the page's prose supports."""
    return _evidence(text, domain, max_len, supported_values)


def _evidence(text, domain, max_len, values):
    _, prose = parse_page(text)
    out = []
    for sent in split_sentences(prose):
        ex = collapse(sent).strip()
        if not (1 <= len(ex) <= max_len):
            continue
        for f, v in values(ex, domain):
            out.append((f, v, ex))
    return out
