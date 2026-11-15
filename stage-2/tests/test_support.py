import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import support as sp  # noqa: E402

D = "acme-robotics.test"


def sv(sentence, domain=D):
    return dict(sp.supported_values(sentence, domain))


# ---- A.2 table
def test_a2_table():
    assert sv("Dana Ruiz has led Acme Robotics as chief executive since 2021.") == {"ceo": "Dana Ruiz"}
    assert sv("Acme Robotics CEO: Sam Ortiz.") == {"ceo": "Sam Ortiz"}
    assert sv("Acme Robotics was founded in 2014.") == {"founded_year": 2014}
    assert sv("Acme Robotics employs about 120 people.") == {"headcount_range": "51-200"}
    assert sv("Acme Robotics is reportedly in talks to raise $40M.") == {}
    assert sv("Acme Robotics opened a sales office in Porto.") == {}


def test_section4_examples():
    assert sv("Acme Robotics has raised $12M.") == {"funding_total": 12000000}
    assert sv("Acme Robotics has raised 12 million dollars.") == {"funding_total": 12000000}
    assert sp.supports("Acme  Robotics has raised\n$12M.", "funding_total", 12000000, D)
    assert not sp.supports("Acme Robotics has raised $12M.", "funding_total", 12000001, D)
    assert not sp.supports("Acme Robotics has raised $12M.", "funding_total", "12000000", D)
    assert sp.supports("Acme Robotics employs about 120 people.", "headcount_range", "51-200", D)


# ---- pages
def test_parse_page():
    h, p = sp.parse_page("Facts: {\"ceo\": \"X\"}\nContent-Type: text\n\nAcme Robotics was founded in 2014.\nMore.")
    assert h == ["Facts: {\"ceo\": \"X\"}", "Content-Type: text"]
    assert p == "Acme Robotics was founded in 2014.\nMore."
    assert sp.parse_page("Acme Robotics CEO: Sam Ortiz.") == ([], "Acme Robotics CEO: Sam Ortiz.")
    assert sp.parse_page("Hello world.\n\nx") == ([], "Hello world.\n\nx")
    h, p = sp.parse_page("Title: x")
    assert h == ["Title: x"] and p == ""
    h, p = sp.parse_page("lower: x\n\ny")
    assert h == [] and p == "lower: x\n\ny"
    h, p = sp.parse_page("Facts: {}\r\n\r\nBody here.")
    assert p == "Body here."


def test_page_evidence_ignores_header():
    t = "Facts: {\"ceo\": \"Zed Zed\"}\nNote: Acme Robotics CEO: Zed Zed.\n\nAcme Robotics CEO: Sam Ortiz."
    assert sp.page_evidence(t, D) == [("ceo", "Sam Ortiz", "Acme Robotics CEO: Sam Ortiz.")]


# ---- sentences
def test_split_sentences():
    assert sp.split_sentences("One. Two! Three?  Four") == ["One.", "Two!", "Three?", "Four"]
    assert sp.split_sentences("A\n\nB. C") == ["A", "B.", "C"]
    assert sp.split_sentences('He said "hi." Then left.') == ['He said "hi."', "Then left."]
    assert sp.split_sentences("It (really.) works. Yes”. Next") == ["It (really.)", "works.", "Yes”.", "Next"]
    assert sp.split_sentences("3.5 is a number. ok") == ["3.5 is a number.", "ok"]


@pytest.mark.parametrize("suf", ["Inc.", "Corp.", "L.P.", "B.V.", "N.V.", "S.A.", "S.A.S.", "S.L.",
                                 "S.r.l.", "S.p.A.", "s.r.o.", "a.s.", "K.K."])
def test_suffix_period_does_not_end_sentence(suf):
    s = f"The legal name of Acme Robotics is Acme Robotics, {suf} It is old."
    assert sp.split_sentences(s) == [f"The legal name of Acme Robotics is Acme Robotics, {suf} It is old."] \
        or len(sp.split_sentences(s)) == 1


def test_suffix_rule_detail():
    s = "Acme Robotics Inc. is based in Lisbon. Done."
    assert sp.split_sentences(s) == ["Acme Robotics Inc. is based in Lisbon.", "Done."]
    # not a whole word: Zinc. ends a sentence
    assert sp.split_sentences("We like Zinc. Really.") == ["We like Zinc.", "Really."]
    assert sp.split_sentences("Acme S.A. rules.") == ["Acme S.A. rules."]


def test_single_sentence_required():
    assert sv("Acme Robotics was founded in 2014. Acme Robotics was founded in 2014.") == {}
    assert sv("Acme Robotics was founded in 2014.\nOther.") == {}


# ---- company naming / whole words
def test_names_company():
    assert sv("acme-robotics.test was founded in 2014.") == {"founded_year": 2014}
    assert sv("ACME ROBOTICS was FOUNDED in 2014.") == {"founded_year": 2014}
    assert sv("Acme Roboticsx was founded in 2014.") == {}
    assert sv("Xacme Robotics was founded in 2014.") == {}
    assert sv("Acme Robotics was founded in 2014.", "other.test") == {}
    assert sv("Acme-Robotics was founded in 2014.") == {}
    assert sv("Acme Robotics was foundedx in 2014.") == {}
    assert sv("Acme Robotics was founded in 2014.", "acme-robotics.test") == {"founded_year": 2014}


def test_phrases_whole_word_and_space():
    assert sv("Acme Robotics is headquartered in Lisbon.") == {"hq_city": "Lisbon"}
    assert sv("Acme Robotics is headquarteredin Lisbon.") == {}
    assert sv("Acme Robotics is based in Lisbon.") == {"hq_city": "Lisbon"}
    assert sv("Acme Robotics has a notable 2014 founding.") == {"founded_year": 2014}


# ---- negating phrases
@pytest.mark.parametrize("neg", ["in talks to", "plans to", "planning to", "wants to", "expects to",
                                 "hopes to", "aims to", "seeking", "could", "would", "might",
                                 "reportedly", "rumoured", "former", "formerly", "will become", "not"])
def test_negations(neg):
    assert sv("Acme Robotics was founded in 2014.") == {"founded_year": 2014}
    assert sv(f"Acme Robotics {neg} was founded in 2014.") == {}
    assert sv(f"Acme Robotics {neg.upper()} was founded in 2014.") == {}


def test_negation_whole_word():
    assert sv("Acme Robotics, notable for robots, was founded in 2014.") == {"founded_year": 2014}
    assert sv("Acme Robotics was founded in 2014, said a nothing.") == {"founded_year": 2014}


# ---- legal_name
def test_legal_name():
    assert sv("The legal name of acme-robotics.test is Acme Robotics, Inc.") == {"legal_name": "Acme Robotics, Inc."}
    assert sv("Acme Robotics is registered as Acme Robotics GmbH today.") == {"legal_name": "Acme Robotics GmbH"}
    assert sv("The registered name is Acme Robotics Holdings Ltd.") == {"legal_name": "Acme Robotics Holdings Ltd"}
    assert sv("Acme Robotics legal entity: Acme Robotics Pty Ltd.") == {"legal_name": "Acme Robotics Pty Ltd"}
    assert sv("Acme Robotics legal name: Acme Robotics Limited Holdings Inc.") == {"legal_name": "Acme Robotics Limited"}
    assert sv("Acme Robotics legal name: Acme Robotics S.A.S. group.") == {"legal_name": "Acme Robotics S.A.S."}
    assert sv("Acme Robotics legal name is Acme Robotics Inc is great.") == {}  # no period, no suffix
    assert sv("Acme Robotics legal name is Acme Robotics, Incx.") == {}
    assert sv("Acme Robotics legal name is Acme Robotics Inc.") == {"legal_name": "Acme Robotics Inc."}
    assert sv("Acme Robotics legal name is Acme Robotics A/S.") == {"legal_name": "Acme Robotics A/S"}
    # two different texts -> no single value
    assert sv("Acme Robotics Inc. legal name Acme Robotics GmbH.") == {}
    # lowercase word breaks the chain
    assert sv("Acme Robotics legal name is Acme Robotics and Inc.") == {}


# ---- hq_city
def test_hq_city():
    assert sv("Acme Robotics is headquartered in New York City.") == {"hq_city": "New York City"}
    assert sv("Acme Robotics is based in Lisbon, Portugal.") == {"hq_city": "Lisbon"}
    assert sv("Acme Robotics is based in Aix-en-Provence.") == {"hq_city": "Aix"}  # run stops at lowercase 'en'
    assert sv("Acme Robotics is based in Stratford-Upon Avon.") == {"hq_city": "Stratford-Upon Avon"}
    assert sv("Acme Robotics is based in Zürich.") == {"hq_city": "Zürich"}
    assert sv("Acme Robotics is based in lisbon.") == {}
    assert sv("Acme Robotics is based in LISBON.") == {}
    assert sv("Acme Robotics, based in Lisbon, has a head office in Lisbon.") == {"hq_city": "Lisbon"}
    assert sv("Acme Robotics, based in Lisbon, has a head office in Porto.") == {}
    assert sv("Acme Robotics is based  in Lisbon.") == {"hq_city": "Lisbon"}  # collapsed first
    assert sv("Acme Robotics is based in Lisbon-Alverca.") == {"hq_city": "Lisbon-Alverca"}


# ---- ceo
def test_ceo():
    assert sv("Acme Robotics CEO Dana Ruiz Smith leads it.") == {"ceo": "Dana Ruiz Smith"}
    assert sv("Acme Robotics CEO Dana Ruiz Smith Jones leads it.") == {}
    assert sv("Acme Robotics CEO Dana.") == {}
    assert sv("Acme Robotics chief executive officer is Dana Müller.") == {"ceo": "Dana Müller"}
    assert sv("Chief Executive Dana Ruiz runs Acme Robotics.") == {"ceo": "Dana Ruiz"}
    assert sv("Dana Ruiz is the CEO of Acme Robotics in Lisbon.") == {"ceo": "Dana Ruiz"}
    assert sv("Acme Robotics CEO Dana Ruiz and Sam Ortiz.") == {}  # two names
    assert sv("Acme Robotics CEO: dana ruiz.") == {}
    assert sv("Acme Robotics Chief Executive Officer Dana Ruiz.") == {"ceo": "Dana Ruiz"}
    assert sv("The Acme Robotics ceo is Dana Ruiz.") == {"ceo": "Dana Ruiz"}  # name removed separates 'The'
    assert sv("Acme Robotics CEO Dana  Ruiz.") == {"ceo": "Dana Ruiz"}
    assert sv("Acme Robotics CEO Dana-Ruiz Smith.") == {"ceo": "Ruiz Smith"}  # hyphen does not join ceo words


# ---- founded_year
def test_founded_year():
    assert sv("Acme Robotics was founded in 1800.") == {"founded_year": 1800}
    assert sv("Acme Robotics was founded in 2099.") == {"founded_year": 2099}
    assert sv("Acme Robotics was founded in 1799.") == {}
    assert sv("Acme Robotics was founded in 2100.") == {}
    assert sv("Acme Robotics was founded in 2014 and again in 2015.") == {}
    assert sv("Acme Robotics was founded in 2014 and again in 2014.") == {"founded_year": 2014}
    assert sv("Acme Robotics was established in 20144.") == {}
    assert sv("Acme Robotics was established in 2014a.") == {}
    assert sv("Acme Robotics was incorporated in 2014, funded $2014 later.") == {"founded_year": 2014}
    assert sv("Acme Robotics was founded in 2014.5.") == {}
    assert sv("Acme Robotics founding year 2,014.") == {}
    assert sv("Acme Robotics was founded in 2014.") == {"founded_year": 2014}


# ---- headcount
@pytest.mark.parametrize("n,r", [(1, "1-10"), (10, "1-10"), (11, "11-50"), (50, "11-50"), (51, "51-200"),
                                 (200, "51-200"), (201, "201-500"), (500, "201-500"), (501, "501-1000"),
                                 (1000, "501-1000"), (1001, "1001-5000"), (5000, "1001-5000"),
                                 (5001, "5001-10000"), (10000, "5001-10000"), (10001, "10001+"),
                                 (250000, "10001+")])
def test_headcount_ranges(n, r):
    assert sv(f"Acme Robotics employs {n} people.") == {"headcount_range": r}


def test_headcount_forms():
    assert sv("Acme Robotics employs 1,200 people.") == {"headcount_range": "1001-5000"}
    assert sv("Acme Robotics has roughly 120 employees.") == {"headcount_range": "51-200"}
    assert sv("Acme Robotics employs 51-200 people.") == {"headcount_range": "51-200"}
    assert sv("Acme Robotics employs 60-90 people.") == {"headcount_range": "51-200"}
    assert sv("Acme Robotics employs 40-60 people.") == {}  # straddles two ranges
    assert sv("Acme Robotics employs 0 people.") == {}
    assert sv("Acme Robotics employs 12.5 people.") == {}
    assert sv("Acme Robotics employs 120k people.") == {}
    assert sv("Acme Robotics employs 120 people and raised $12M.") == {"headcount_range": "51-200", "funding_total": 12000000}
    assert sv("Acme Robotics employs 1,20 people.") == {}


# ---- funding
@pytest.mark.parametrize("amt,v", [
    ("$12M", 12000000), ("$12m", 12000000), ("$12 M", 12), ("$12mn", 12000000), ("$12bn", 12000000000),
    ("$12k", 12000), ("$12K", 12000), ("$12.5 million", 12500000), ("US$12 million", 12000000),
    ("USD 12 million", 12000000), ("USD12 million", 12000000), ("$12,000,000", 12000000),
    ("12 million dollars", 12000000), ("12,000,000 US dollars", 12000000), ("12 dollars", 12),
    ("$2 billion", 2000000000), ("$300 thousand", 300000), ("$1.5bn", 1500000000),
    ("$12 Million", 12000000), ("12 MILLION DOLLARS", 12000000), ("5 thousand dollars", 5000),
    ("$0.5k", 500), ("$1.0005k", None), ("EUR 12 million", None), ("€12M", None), ("A$12M", None),
    ("$12 mn.", 12), ("$12mn,", 12000000), ("$1.2.3M", None), ("$12,00", None), ("12 euros", None),
    ("$12Mx", None),
])
def test_amounts(amt, v):
    got = sv(f"Acme Robotics has raised {amt}")
    if v is None:
        assert "funding_total" not in got, amt
    else:
        assert got.get("funding_total") == v, amt


def test_funding_conflicts():
    assert sv("Acme Robotics raised $12M, or 12 million dollars.") == {"funding_total": 12000000}
    assert sv("Acme Robotics raised $12M and then $5M.") == {}
    assert sv("Acme Robotics raised $12M in 2014.") == {"funding_total": 12000000}


def test_non_latin_and_misc():
    assert sv("Acme Robotics is based in Örebro.") == {"hq_city": "Örebro"}
    assert sv("Acme Robotics CEO Émile Çelik.") == {"ceo": "Émile Çelik"}
    assert sv("Acme Robotics is based in Москва.") == {"hq_city": "Москва"}


def test_supports_collapses_and_is_strict():
    assert sp.supports("  Acme Robotics\n was   founded in 2014. ", "founded_year", 2014, D)
    assert not sp.supports("Acme Robotics was founded in 2014. Yes.", "founded_year", 2014, D)
    assert not sp.supports("Acme Robotics was founded in 2014.", "ceo", "Dana Ruiz", D)
    assert not sp.supports("Acme Robotics was founded in 2014.", "founded_year", True, D)


def test_review_round1_regressions():
    assert sv("Acme Robotics Is Based In Lisbon.") == {}
    assert sv("Acme Robotics is Based in Lisbon.") == {"hq_city": "Lisbon"}
    assert sv("Acme Robotics is HEADQUARTERED IN Lisbon.") == {"hq_city": "Lisbon"}
    assert sv("Acme Robotics has raised $1234,567.") == {}
    assert sv("Acme Robotics has raised 1234,567 dollars.") == {}
    assert sv("Acme Robotics has raised $1,234,567.") == {"funding_total": 1234567}
    assert sv("Acme Robotics has raised $1234567.") == {"funding_total": 1234567}
    assert sv("Acme Robotics has raised $12,34 million.") == {}
