"""The email validator (SPEC §4.3). Deterministic; checks a composed email against the TRUSTED
task input (the DB copy), never the batch file. Returns a list of errors; empty = valid.

Rules, per sentence kind:
  candidate_fact   cites >=1 claim from the task (all are CONFIRMED and non-historical); not
                   only caveat claims; every number and skill term is in a cited claim;
                   in-progress / ended wording follows the cited claims' project status.
  opportunity_fact jd_quote is an exact substring of the JD (whitespace-insensitive); numbers
                   and skill terms in the sentence are in the quote; no first-person
                   accomplishment ("I built ...").
  company_fact     page_id is one of the task's pages and page_quote is an exact substring of
                   its text; same number/skill/first-person rules.
  connective       no numbers, no skill terms, no first-person accomplishment.
  link             at most MAX_LINKS (2) per email, each to a different repo; exactly one
                   URL, equal to the `repo_url`
                   (https://github.com/<owner>/<repo> from projects.yaml) of a cited claim's
                   project; every cited claim is from that project; otherwise candidate_fact
                   rules on the text without the URL.
Fixed shape (`shape` in the task, decision 038):
  - the sentences and the subject are exactly the task's;
  - the ask is in the first two sentences;
  - a changed line says nothing about the company (an owner edit may still override).
Closing (`closing` in the task, decision 042): the email ends with exactly those lines and asks
a question.
Whole email:
  - a cited result with an attached caveat bans comparison terms (config/comparison_terms.txt)
    everywhere, except a term that appears in a claim cited by that same sentence (e.g. the
    caveat's own wording, or "Llama-3" as a tool the owner used);
  - every number in the subject is in a cited claim or quote;
  - the company name appears; no URLs, email addresses, greetings or sign-offs in sentences;
  - word limit per kind; no banned phrase (config/banned_phrases.txt).
Style warnings (never errors) are in style.py.
"""

from __future__ import annotations

import re

from ia.core.ai.schemas import X_DM_CHARS, EmailComposeInput, EmailComposeOutput, EmailSentence
from ia.outreach.style import ASK
from ia.profile import wording
from ia.profile.validator import numbers, skill_mentioned, ws

_FIRST_PERSON = re.compile(r"\b(I|I'm|I've|I'd|my|me|we|our|myself)\b", re.I)
_ACCOMPLISHED = re.compile(
    r"\b(built|led|improved|achieved|developed|designed|implemented|created|shipped|launched|"
    r"optimi[sz]ed|trained|deployed|architected|engineered|reduced|increased|won|wrote|"
    r"published|fixed|solved|secured|ranked|scored|delivered|worked on|contributed)\b",
    re.I,
)
_URL = re.compile(r"https?://|www\.|\b[\w.-]+\.(com|ai|io|in|org|dev|co)\b/", re.I)
_ANY_URL = re.compile(r"(?:https?://|www\.)\S+|\b[\w.-]+\.(?:com|ai|io|in|org|dev|co)/\S*", re.I)
MAX_LINKS = 2  # owner, 2026-12-09: e.g. both project repos in one email
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
_GREETING = re.compile(r"^\s*(hi|hello|hey|dear|greetings)\b", re.I)
_SIGNOFF = re.compile(
    r"^\s*(best|regards|best regards|thanks|thank you|sincerely|cheers)\s*[,.!]?\s*$", re.I
)


def load_list(path) -> list[str]:  # noqa: ANN001
    """One phrase per line; # comments and blank lines skipped."""
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]


def term_pattern(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-]){re.escape(term)}(?![\w])", re.I)


def _check_restricted(inp: EmailComposeInput, out: EmailComposeOutput) -> list[str]:
    """Owner rule: the restricted project (research internship) is never the lead."""
    proj = {c.id: c.project for c in inp.claims}
    name = inp.restricted_project
    errs: list[str] = []
    seen_other = False
    uses = 0
    for i, s in enumerate(out.sentences):
        projects = {proj.get(c) for c in s.claim_ids} - {None}
        if name in projects:
            uses += 1
            if not inp.restricted_allowed:
                errs.append(f"sentences[{i}]: {name} is not cited for this company")
                continue
            if s.kind != "candidate_fact" or not seen_other:
                errs.append(f"sentences[{i}]: {name} only as a supporting candidate_fact after "
                            "a sentence about another project")  # fmt: skip
            if numbers(s.text):
                errs.append(f"sentences[{i}]: no results or numbers about {name}")
        elif projects:
            seen_other = True
    if uses > 1 and inp.restricted_allowed:
        errs.append(f"at most one sentence about {name}")
    return errs


# "no claims about the company": addressing them, or saying the work is like theirs.
_ABOUT_THEM = re.compile(
    r"\b(you|your|yours|you're)\b|\b(similar|relevant|related|relates|applies) to\b|"
    r"\bsame (problem|kind|work)\b", re.I)  # fmt: skip


def is_fixed(inp: EmailComposeInput, s: EmailSentence) -> bool:
    """The sentence is one of the task's own fixed lines, unchanged."""
    return any(w.text == s.text and w.kind == s.kind and w.claim_ids == s.claim_ids
               for w in [*inp.shape, *inp.closing])  # fmt: skip


def _check_shape(inp: EmailComposeInput, out: EmailComposeOutput) -> list[str]:
    errs: list[str] = []
    subject = f"{inp.subject_prefix or ''}{inp.company}{inp.subject_suffix or ''}"
    if out.subject != subject:
        errs.append(f"subject must be exactly {subject!r}")
    if not any(ASK.search(s.text) for s in out.sentences[:2]):
        errs.append("the ask must be in the first two sentences")
    if out.sentences != inp.shape:
        errs.append("the sentences must be exactly the task's `shape` (text, order, claims)")
    for i, s in enumerate(out.sentences):
        if is_fixed(inp, s):
            continue
        # The name is matched with its capitals: "Evidence" is a company, "evidence" is a word.
        if s.kind in ("company_fact", "opportunity_fact", "post_fact") or \
                _ABOUT_THEM.search(s.text) or re.search(rf"\b{re.escape(inp.company)}\b", s.text):
            errs.append(f"sentences[{i}]: says something about the company")
    return errs


def dm_chars(greet_as: str | None, out: EmailComposeOutput) -> int:
    """Length of the DM as sent: "Hey <name>, " + sentences joined by spaces."""
    return len(f"Hey {greet_as or 'x'}, " + " ".join(s.text.strip() for s in out.sentences))


def word_count(out: EmailComposeOutput) -> int:
    return sum(len(s.text.split()) for s in out.sentences)


def _skills_in(text: str, taxonomy: dict[str, list[str]]) -> set[str]:
    return {k for k, aliases in taxonomy.items() if skill_mentioned(k, aliases, text)}


def _first_person_accomplishment(text: str) -> bool:
    return bool(_FIRST_PERSON.search(text) and _ACCOMPLISHED.search(text))


def _check_quoted(s: EmailSentence, quote: str, inp: EmailComposeInput, where: str) -> list[str]:
    errs = []
    extra = numbers(s.text) - numbers(quote)
    if extra:
        errs.append(f"numbers not in the {where} quote: {sorted(extra)}")
    sk = _skills_in(s.text, inp.skills_taxonomy) - _skills_in(quote, inp.skills_taxonomy)
    if sk:
        errs.append(f"skill terms not in the {where} quote: {sorted(sk)}")
    if _first_person_accomplishment(s.text):
        errs.append(f"{where} sentences may not state what the candidate did")
    return errs


def _check_link(inp: EmailComposeInput, s: EmailSentence) -> tuple[str, list[str]]:
    """The one allowed URL: a cited claim's project repo, exactly. Returns (text without the
    URL, errors); the remaining text is then checked like a candidate_fact."""
    claims = {c.id: c for c in inp.claims}
    urls = [u.rstrip(".,;:)") for u in _ANY_URL.findall(s.text)]
    if len(urls) != 1:
        return s.text, [f"a link sentence has exactly one URL (found {len(urls)})"]
    cited = [claims[c] for c in s.claim_ids if c in claims]
    repos = {c.repo_url for c in cited}
    if not cited:
        return s.text, []  # unknown claims are reported by the claim checks
    if None in repos or len(repos) != 1:
        return s.text, ["a link sentence cites claims of exactly one project that has a repo"]
    want = repos.pop()
    if urls[0] != want:
        return s.text, [f"link URL must be exactly {want} (the cited project's repo)"]
    return s.text.replace(urls[0], " ", 1), []


def check_sentence(inp: EmailComposeInput, s: EmailSentence) -> list[str]:  # noqa: C901
    claims = {c.id: c for c in inp.claims}
    errs: list[str] = []
    if "\n" in s.text:
        errs.append("one sentence per item (no line breaks)")
    text = s.text
    if s.kind == "link":
        text, link_errs = _check_link(inp, s)
        errs += link_errs
    if _URL.search(text) or _EMAIL.search(text):
        errs.append("no URLs or email addresses in sentences (the signature has links)")
    if _GREETING.match(s.text) or _SIGNOFF.match(s.text):
        errs.append("no greeting or sign-off lines (the app adds them)")
    used = {
        "claim_ids": bool(s.claim_ids),
        "jd_quote": s.jd_quote is not None,
        "page": s.page_id is not None or s.page_quote is not None,
        "post_quote": s.post_quote is not None,
    }
    allowed = {"candidate_fact": "claim_ids", "opportunity_fact": "jd_quote",
               "company_fact": "page", "connective": None, "link": "claim_ids",
               "post_fact": "post_quote"}[s.kind]  # fmt: skip
    for k, v in used.items():
        if v and k != allowed:
            errs.append(f"{s.kind} must not carry {k}")

    if s.kind in ("candidate_fact", "link"):
        if not s.claim_ids:
            return [*errs, f"{s.kind} must cite >=1 claim"]
        unknown = [c for c in s.claim_ids if c not in claims]
        if unknown:
            return [*errs, f"claims not in this task (only confirmed claims given): {unknown}"]
        cited = [claims[c] for c in s.claim_ids]
        if all(c.caveat_of for c in cited):
            errs.append("a caveat claim is never cited on its own; cite the result it qualifies")
        claim_text = " ".join(c.text for c in cited)
        extra = numbers(text) - numbers(claim_text)
        if extra:
            errs.append(f"numbers not in the cited claims: {sorted(extra)}")
        cited_skills = set().union(*(set(c.skills) for c in cited))
        sk = (
            _skills_in(text, inp.skills_taxonomy)
            - cited_skills
            - _skills_in(claim_text, inp.skills_taxonomy)
        )
        if sk:
            errs.append(f"skill terms not in the cited claims: {sorted(sk)}")
        for c in cited:
            status = "in_progress" if c.qualifier == "in_progress" else c.project_status
            if status:
                errs += [f"{c.id}: {e}" for e in wording.check(text, status, "project")]
    elif s.kind == "opportunity_fact":
        if inp.jd_text is None:
            errs.append("opportunity_fact needs a job; this email has no JD (use company_fact)")
        elif not s.jd_quote or len(ws(s.jd_quote)) < 8:
            errs.append("opportunity_fact needs a jd_quote of at least 8 characters")
        elif ws(s.jd_quote) not in ws(inp.jd_text):
            errs.append(f"jd_quote not found verbatim in the JD: {s.jd_quote[:80]!r}")
        else:
            errs += _check_quoted(s, s.jd_quote, inp, "JD")
    elif s.kind == "company_fact":
        pages = {p.page_id: p for p in inp.pages}
        if s.page_id not in pages:
            errs.append(f"page_id {s.page_id} is not one of this task's pages {sorted(pages)}")
        elif not s.page_quote or len(ws(s.page_quote)) < 8:
            errs.append("company_fact needs a page_quote of at least 8 characters")
        elif ws(s.page_quote) not in ws(pages[s.page_id].text):
            errs.append(f"page_quote not found verbatim on page {s.page_id}: {s.page_quote[:80]!r}")
        else:
            errs += _check_quoted(s, s.page_quote, inp, "page")
    elif s.kind == "post_fact":
        if inp.x_post is None:
            errs.append("post_fact is only for X DMs (this task has no x_post)")
        elif not s.post_quote or len(ws(s.post_quote)) < 8:
            errs.append("post_fact needs a post_quote of at least 8 characters")
        elif ws(s.post_quote) not in ws(inp.x_post.text):
            errs.append(f"post_quote not found verbatim in the X post: {s.post_quote[:80]!r}")
        else:
            errs += _check_quoted(s, s.post_quote, inp, "post")
    else:  # connective
        if numbers(s.text):
            errs.append(f"connective sentences contain no numbers: {sorted(numbers(s.text))}")
        sk = _skills_in(s.text, inp.skills_taxonomy)
        if sk:
            errs.append(f"connective sentences contain no skill terms: {sorted(sk)}")
        if _first_person_accomplishment(s.text):
            errs.append("connective sentences may not state what the candidate did")
    return errs


def check(inp: EmailComposeInput, out: EmailComposeOutput) -> list[str]:
    claims = {c.id: c for c in inp.claims}
    errors: list[str] = []
    for i, s in enumerate(out.sentences):
        if is_fixed(inp, s):  # the app's own text: only its claims must still be confirmed
            if gone := [c for c in s.claim_ids if c not in claims]:
                errors.append(f"sentences[{i}]: claims not confirmed: {gone}")
            continue
        errors += [f"sentences[{i}]: {e}" for e in check_sentence(inp, s)]
    if inp.shape:
        errors += _check_shape(inp, out)
    if inp.closing:
        if out.sentences[-len(inp.closing):] != inp.closing:
            errors.append("the last sentences must be exactly the task's `closing`")
        if not any("?" in s.text for s in out.sentences):
            errors.append("the email must ask its question")
    links = [s for s in out.sentences if s.kind == "link"]
    if len(links) > MAX_LINKS:
        errors.append(f"at most {MAX_LINKS} link sentences per email")
    urls = [u.rstrip(".,;:)") for s in links for u in _ANY_URL.findall(s.text)]
    if len(urls) != len(set(urls)):
        errors.append("each repo is linked at most once per email")

    # caveated result cited anywhere -> no comparison language anywhere
    cited_ids = {cid for s in out.sentences for cid in s.claim_ids if cid in claims}
    caveated = sorted(cid for cid in cited_ids if claims[cid].caveats)
    if caveated:
        pats = [(t, term_pattern(t)) for t in inp.comparison_terms]
        for t, p in pats:
            if p.search(out.subject):
                errors.append(f"subject: comparison term {t!r} while citing caveated {caveated}")
        for i, s in enumerate(out.sentences):
            own = " ".join(claims[c].text for c in s.claim_ids if c in claims)
            hits = [t for t, p in pats if p.search(s.text) and not p.search(own)]
            if hits:
                errors.append(f"sentences[{i}]: comparison terms {hits} while citing caveated "
                              f"results {caveated} (their numbers are not comparable)")  # fmt: skip

    support = " ".join(
        [claims[c].text for c in cited_ids]
        + [s.jd_quote or "" for s in out.sentences]
        + [s.page_quote or "" for s in out.sentences]
        + [s.post_quote or "" for s in out.sentences]
    )
    if inp.kind == "x_dm":
        n = dm_chars(inp.recipient_greeting, out)
        if n > X_DM_CHARS:
            errors.append(f"X DM is {n} characters with the greeting; the limit is {X_DM_CHARS}")
    subj = out.subject
    if inp.subject_prefix is not None:
        pre, suf = inp.subject_prefix, inp.subject_suffix or ""
        if subj.startswith(pre) and subj.endswith(suf):  # a suggestion only (decision 024)
            subj = subj[len(pre):len(subj) - len(suf)]  # the fixed parts are the owner's
    if inp.restricted_project:
        errors += _check_restricted(inp, out)
    have = {c.id for c in inp.claims}
    for rid in inp.required_claim_ids:
        if rid in have and rid not in cited_ids:
            errors.append(f"cite {rid} (required in every first email)")
    extra = set() if inp.shape else numbers(subj) - numbers(support)
    if extra:
        errors.append(f"subject: numbers not in any cited claim or quote: {sorted(extra)}")
    if _URL.search(out.subject) or _EMAIL.search(out.subject):
        errors.append("subject: no URLs or email addresses")

    full = out.subject + "\n" + "\n".join(s.text for s in out.sentences)
    if inp.company.lower() not in full.lower():
        errors.append(f"the company name {inp.company!r} must appear")
    n = word_count(out)
    if n > inp.word_limit:
        errors.append(f"{n} words; the limit for {inp.kind} is {inp.word_limit}")
    low = full.lower().replace(inp.company.lower(), "")  # the name may contain a banned word
    banned = [b for b in inp.banned_phrases if b.lower() in low]
    if banned:
        errors.append(f"banned phrases: {banned}")
    return errors
