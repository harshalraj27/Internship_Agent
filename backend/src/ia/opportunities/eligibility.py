"""Deterministic eligibility: ELIGIBLE / INELIGIBLE / UNCERTAIN, with per-rule reasons.

Every rule returns a verdict, a reason, and (when it fired on the JD) the exact JD quote.
The overall verdict is the worst one: INELIGIBLE > UNCERTAIN > ELIGIBLE. Rules never guess:
missing information is UNCERTAIN with what to check. `status` splits the verdict into the five
answers shown to the owner (decision 034, e4). Candidate facts come from
config/scoring.yaml `candidate:` (graduation year, home country) - SPEC §2.2.
"""

from __future__ import annotations

import re
import textwrap
from dataclasses import asdict, dataclass
from typing import Literal

from ia.core.ai import rules as jd_rules
from ia.core.ai.schemas import JdExtractOutput
from ia.opportunities import roles

RULES_VERSION = "e9"
_ORDER = {"ELIGIBLE": 0, "UNCERTAIN": 1, "INELIGIBLE": 2}
_BRANCH = re.compile(
    r"\b(computer science|computer engineering|software engineering|electrical|"
    r"electronics|information technology|math\w*|statistics|cs|cse|ece|eee|circuital)\b",
    re.I,
)
_NON_SUMMER = re.compile(r"\b(winter|fall|autumn|spring)\b", re.I)
_SUMMER = re.compile(r"\bsummer\b", re.I)


# ---- conditions read from the JD's own words (e2). The extractor drops or shortens many of them
# ("Must graduate before Summer 2028" came back as no year), so they are read here as well.
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_SEASONS = {"spring": (1, 6), "summer": (6, 8), "fall": (9, 12), "autumn": (9, 12),
            "winter": (12, 12)}  # fmt: skip
_DATE = re.compile(
    r"\b(?:(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?|"
    r"(spring|summer|fall|autumn|winter))?[\s,/-]*(?:of\s+)?(20[2-3]\d)\b", re.I)  # fmt: skip
# Not "graduate students" or "graduate program": there the word is a level, not a date.
_GRADUATE = re.compile(
    r"\bgraduat(?:es?|ing|ion)\b(?!\s+(?:stud|program|degree|school|level|research|intern))", re.I)
# "Summer 2027 internship" dates the job, not the graduation.
_JOB_DATE = re.compile(r"\s*(?:\w+\s+)?(?:intern|program|start|cohort|season|full.time)", re.I)
_STUDIES = re.compile(r"\b(pursuing|pursuit|enrolled|graduat\w*|working towards?)\b", re.I)
_HIGHER = re.compile(r"\b(master'?s?|m\.?s\.?c?|ph\.?\s?d|doctoral|doctorate|mba)\b", re.I)
_LOWER = re.compile(r"\b(bachelor['’]?s?|undergrad\w*|b\.?\s?s\.?c?|b\.?tech|b\.e|b\.?a|ba/bs|"
                    r"associate'?s?|or higher|or above|(?:college|university) or)\b", re.I)
_PLACES = {
    "the US": r"united states|u\.s\.a?|USA?|american", "Canada": r"canad(?:a|ian)",
    "the UK": r"united kingdom|u\.k\.|UK|british", "Serbia": r"serbian?", "Spain": r"spain|spanish",
    "Germany": r"german(?:y)?", "France": r"france|french", "Ireland": r"ireland|irish",
    "Singapore": r"singapore(?:an)?", "Poland": r"poland|polish", "Israel": r"israeli?",
    "Australia": r"australian?", "the Netherlands": r"netherlands|dutch",
    "Switzerland": r"switzerland|swiss", "Japan": r"japan(?:ese)?", "China": r"china|chinese",
    "Brazil": r"brazil(?:ian)?", "Mexico": r"mexic(?:o|an)", "Europe": r"europe(?:an)?|EU",
    "Denmark": r"denmark|danish", "Sweden": r"sweden|swedish", "Austria": r"austrian?",
    "Italy": r"ital(?:y|ian)", "Portugal": r"portugal|portuguese", "Romania": r"romanian?",
    "Belgium": r"belgium|belgian", "Qatar": r"qatari?", "the UAE": r"UAE|emirat(?:es|i)",
}  # fmt: skip
_OPTIONAL = re.compile(r"\b(preferred|nice to have|is a plus|bonus|ideally)\b", re.I)
# "or equivalent experience", "or you have equivalent experience"; not "or equivalent degree", and
# not "or equivalent experience is not accepted"
_EXPERIENCE = (
    r"\bor,? (?:alternatively,? )?(?:(?:you|candidates?|applicants?|those|who|can|have|has|hold|"
    r"possess|bring|demonstrate|show|with|through|an?|the|your) ){0,5}(?:\w+ )?"
    r"(?:equivalent|comparable) (?:\w+ ){0,5}(?:experience|expertise|background)\b"
    r"(?! (?:(?:is|are|will|does|do|can|may) ?(?:not|n['’]t)|cannot|won['’]t|isn['’]t)\b)")
_OTHER_ROUTE = re.compile(rf"{_EXPERIENCE}|\bor\b[^.;]{{0,20}}\bself-taught\b", re.I)
_SCHOOL = r"(?:universit(?:y|ies)|colleges?|institutions?|schools?|degree program(?:me)?s?)"
# Education conditions that `studies` cannot decide (e5 to e8), the most restrictive
# first. Each pattern is a condition put to the applicant, never a bare keyword: "work with
# researchers from Stanford University" matches none.
_POST = (r"\b(?:[Mm]aster['’]?s\b(?!\s+of\b)|Masters?['’]?\s+(?:degree|student)|M\.?\s?Tech\b|"
         r"M\.?Phil\b|M\.S\.?|MSc?\b(?!\s+(?:Office|SQL|Excel|Teams|Azure|Word))|MBA\b|"
         r"P[Hh]\.?\s?[Dd]\b|[Dd]octora(?:l|te)\b|[Pp]ost-?\s?[Gg]rad\w*|[Pp]ost-?[Dd]oc\w*|"
         r"[Gg]raduate (?:[Ss]tudents?|programs?|school|degrees?)\b|"
         r"[Gg]raduate-level (?:candidates?|students?)\b|"
         r"[Ll]aurea [Mm]agistrale|Staatsexamen|Diplom-?[Ii]ng\w*)")
_FIRST_DEGREE = (r"(?:[Bb]achelor\w*(?:['’]s?)?|B\.?S\.?c?|B\.?\s?Tech|B\.?E\.?|[Uu]ndergraduate|"
                 r"[Uu]niversity|[Cc]ollege|[Aa]cademic)")
_CAMPUS = (r"(?:(?:[A-Z][\w&.'’-]*\s+){1,4}(?:University|College|Institute|School|Polytechnic)\b|"
           r"(?:University|College|Institute|School)\s+of\s+[A-Z]\w+|"
           r"\b(?:TU|ETH|EPFL|MIT|CMU|UC|IITs?|IIITs?|NITs?|BITS)\b(?:\s+[A-Z]\w+)?)")
_ASKS = (r"(?i:\b(?:must|only|exclusive(?:ly)?|open to|limited to|restricted to|reserved for|"
         r"eligible|requires?|required|looking for|seeking|intended for|aimed at|designed for|"
         r"you are|you['’]re|you should|applicants?|candidates?|currently|this (?:one|role|"
         r"internship|position|program(?:me)?) is for)\b)")
_UNREAD = tuple((re.compile(pat), why) for pat, why in (
    (r"(?i:\b(?:you (?:currently )?study|you are studying|you['’]re studying|studying|enrol?led|"
     r"matriculated|registered)\s+(?:as an? [\w ]{0,20})?(?:at|in|with)\s+(?:the\s+)?)(?:"
     rf"{_CAMPUS})|(?i:\b(?:study|studying)\s+at\s+(?:the\s+)?)[A-Z]|"
     rf"{_ASKS}.*(?:(?i:\bstudents?\s+(?:at|of|from)\s+(?:the\s+)?|\battend(?:ing)?\s+(?:the\s+)?)"
     rf"{_CAMPUS}|{_CAMPUS}\s+(?i:students?\b))|{_CAMPUS}\s+(?i:students?\s+only\b)",
     "asks for a student of a named university"),
    (rf"^\W*(?i:(?:an?|completed|minimum|required:?|senior or)\s+)*{_POST}|"
     rf"(?i:\b(?:minimum|required) (?:education|degree)(?: level)?\s*:)\s*{_POST}|"
     rf"{_ASKS}.*{_POST}|{_POST}.*(?i:\b(?:required|only|students?|scholars?|candidates?)\b)|"
     rf"(?i:\b(?:pursuing|pursuit|enrol?led|working towards?)\b).*{_POST}",
     "names a postgraduate degree"),
    (r"(?i:\bhigh[- ]school (?:students?|seniors?|juniors?)\b|\benrol?led in high school\b|"
     r"\b(?:diploma|polytechnic|ITI) (?:holders?|students?)\b|\benrol?led (?:in|on) an? "
     r"(?:co-?op|apprentic\w+|exchange|vocational|dual)\b|\blaw students?\b|\b(?:your|a) law "
     r"degree\b|\benrol?led (?:in|at) [^.;]{0,40}\blaw school\b|"
     r"\b[1-3]L\b(?=[^.;]{0,40}\b(?:students?|law|J\.?D)\b)|"
     r"\bJ\.?D\.? (?:students?|candidates?|degree|program)\b)",
     "asks for another kind of student"),
    (r"(?i:\b(?:completed|finished|earned|obtained|hold(?:s|ing)?|possess(?:es)?|have|has)\s+"
     rf"(?:an?|your|their)?\s*(?:\w+\s+)?){_FIRST_DEGREE}\s+(?i:degree|diploma)|"
     r"(?i:\b(?:completed|hold(?:s|ing)?|possess(?:es)?|have|has)\s+an?\s+(?:degree|bachelor))|"
     r"(?i:\b(?:recent|new) (?:\w+ )?grad(?:uate)?s?\b|\balready graduated\b)",
     "asks for a degree already completed"),
    (rf"{_ASKS}.*(?i:\b(?:dissertation|thesis)\b)|(?i:\b(?:dissertation|thesis)\b).*{_ASKS}|"
     r"(?i:\b(?:writ(?:e|ing)|working on|finishing|completing) (?:your|their|an?)\b[^.;]{0,25}"
     r"\b(?:dissertation|thesis)\b)", "ties the job to a dissertation or thesis"),
    (r"(?i:\b(?:final|last|penultimate|pre-final|first|second|third|fourth|fifth|[1-5](?:st|nd|rd|"
     r"th))[- ]year\b(?=[^.;]*\b(?:students?|undergrad\w*|bachelor\w*|degree|universit\w+|"
     r"college|stud(?:y|ies))\b)|\b(?:students?|undergrad\w*)\b[^.;]{0,30}\b(?:final|"
     r"penultimate|first|second|third|fourth) year\b|\bsophomores?\b|\brising (?:(?:"
     r"undergraduate|college) )?(?:juniors?|seniors?)\b|\bfreshm[ae]n\b|"
     r"\b(?:junior|senior) (?:years?|standing)\b|"
     r"\b(?:junior|senior)[- ]level undergrad\w*|\bin year \d (?:or \d )?of (?:your|an?|the)\b|"
     r"\b(?:minimum|least|completed?|finished|in (?:your|their|the)|your|from|currently)\b"
     r"[^.;]{0,20}\b(?:[1-8](?:st|nd|rd|th)|first|second|third|fourth|fifth|sixth|seventh|"
     r"eighth) semester\b|"
     r"\b[1-8](?:st|nd|rd|th) semester (?:students?|completed|or (?:above|higher|later))\b|"
     r"\bmonths (?:remaining|left) (?:before|until|to) graduat\w+|"
     r"\b(?:must|expected|expect|required)\b[^.;]{0,30}\bgraduat\w+ within\b|\ba (?:junior|senior) "
     r"in an? \w*\s?(?:undergrad|college|university|degree)|"
     r"\bjuniors?,?\s+(?:(?:or|and)\s+)?seniors?\b(?=[,.)]|$|\s+(?:or|year|standing|pursuing|"
     r"in)\b))", "names a year of study"),
))  # fmt: skip
# "Pursuing a <something>" where <something> is no word for a first degree or for studies at large.
_PURSUES = re.compile(r"\b(?:currently pursuing|pursuing an?|enrol?led (?:in|on) an?|"
                      r"working towards? an?|studying (?:for|towards?) an?)\s+(.{3,})", re.I)
_STUDY_WORDS = re.compile(
    r"\b(?:degrees?|diplomas?|certificates?|program(?:me)?s?|courses?|universit\w+|colleges?|"
    r"stud(?:y|ies)|majors?|minors?|school|science|engineering|technology|mathematics|"
    # and what people pursue that is no study at all
    r"careers?|passions?|goals?|roles?|jobs?|opportunit\w+|interests?|ideas?|projects?|plans?|"
    r"missions?|visions?|strateg\w+|research|solutions?|problems?|excellence|growth|"
    r"proficien\w+|fluency|mastery|understanding|skills?|knowledge)\b", re.I)
# Said about somebody else, said not to matter, or an invitation to more people. Each names its
# subject: "our team is looking for PhD students" must not count as talk about the team.
# People the job serves: taken out of a clause, not a reason to skip it.
_SERVED = re.compile(
    r"\b(?:helps?|serves?|teach(?:es)?|mentors?|tutors?|work(?:ing)? with|(?:tools?|platforms?|"
    r"products?) for)\s+(?:\w+\s+){0,2}students?\b", re.I)  # fmt: skip
# "We support you in writing your thesis" is an offer; "you will write your thesis" is not.
_THESIS = r"\b(?:thesis|theses|dissertation)\b"
_THESIS_OFFER = re.compile(
    r"\b(?:support|help|assist|guide|supervise|mentor)s?\s+(?:you|them|students?|interns?)\b"
    rf"[^.;]{{0,60}}{_THESIS}|\b(?:support|help|guidance|supervision) (?:with|for|in|on)\b"
    rf"[^.;]{{0,40}}{_THESIS}|\b(?:opportunity|chance|possib\w+|option)\b[^.;]{{0,40}}{_THESIS}|"
    rf"\b(?:may|can|could)\b[^.;]{{0,40}}{_THESIS}|{_THESIS} (?:support|supervision)\b", re.I)
_THESIS_NEEDED = re.compile(
    r"\b(?:must|required?|requires|need to|have to|only|looking for|seeking|intended for|"
    r"you (?:will|are) (?:be )?(?:writ|work|complet|finish)\w*|for (?:students|people|"
    r"candidates))\b", re.I)
_NOT_ASKED = re.compile(
    r"\b(?:our|the) (?:\w+ ){0,3}(?:founders?|team|researchers?|engineers?|mentors?|scientists?|"
    r"advisors?|partners?|colleagues?|alumni|customers?) (?:hold|have|has|met|studied|graduated|"
    r"includes?|come|are (?:schools|graduates|from|(?:\w+ )?students))\b|\bwe['’]re new\b|"
    r"\b(?:grads?|graduates?|interns?|students?) have (?:built|shipped|worked|gone|led)\b|"
    r"\bfor any candidates who\b|\balready graduated\b.*\bapply (?:to|for)\b|"
    r"\balso (?:\w+ )?(?:encouraged|welcome|invited|considered)\b|"
    r"\b(?:no|not|without|don['’]t (?:need|require))\b[^.;,]{0,25}\b(?:degrees?|ph\.?d|diploma)\b|"
    r"\b(?:degrees?|ph\.?d|diploma)\s+(?:(?:is|are)\s+)?not\b|\bnon-?\s?ph\.?d\b|"
    r"^co-?ops are\b", re.I)  # fmt: skip
_BIOGRAPHY = re.compile(r"\([^)]{0,80}\b(?:founder|CEO|CTO|CFO|COO)\b", re.I)
_PAY = re.compile(r"\$\s?\d", re.I)
_FIRM = re.compile(r"\b(?:must|required|only|pursuing|enrol?led|seeking|looking for|studying|"
                   r"students?|candidates?)\b", re.I)  # fmt: skip
_SIZE = (r"(?:(?:big|huge|strong|definite|major|great|significant|real|distinct|clear|added|"
         r"massive|further|additional|extra) )")  # fmt: skip
# "not required" is no wish, but it takes the phrase before it out of the conditions all the same
_NOT_NEEDED = (r"(?:\bnot|n['’]t) (?:strictly |necessarily |absolutely )?(?:(?:required|necessary|"
               r"mandatory|needed|essential)\b|an? (?:must|requirement)\b)")
# Never "not a plus", "not optional", "not just a plus": those say that it counts.
_WISH = re.compile(
    r"(?:(?<!\bnot )(?<!n['’]t )(?<!\bjust )(?<!\bmerely )(?<!\bthan )\b(?:prefer+ed|"
    rf"preferabl[ey]|nice[- ]to[- ]haves?|(?:is|are|an?) (?:an? )?{_SIZE}?(?:plus|bonus|advantage)|"
    rf"{_SIZE}(?:plus|bonus|advantage)|(?<!\bwho )(?<!\byou )(?:is|are|be) an? {_SIZE}?asset|"
    r"plus if|bonus|ideally|desir(?:ed|able)|beneficial|optional|good to have|welcome but)\b|"
    rf"{_NOT_NEEDED})", re.I)  # fmt: skip
# "that's", "it would be", "which is definitely": a word for what was said before, up to the wish
_THAT = (r"(?:that|this|it|which)(?:['’](?:s|d|ll))?(?: (?:is|would|will|can|could|may|be|also|"
         r"definitely|certainly|really|always|considered|seen|as|counts?))*")
_WISH_IN_BRACKETS = re.compile(
    rf"\(\s*(?:{_THAT} )?(?:strongly |highly )?(?:preferred|optional|desired|ideally|nice to have|"
    rf"not required|(?:an? )?{_SIZE}?(?:plus|bonus|advantage))\s*\)", re.I)  # fmt: skip
# "That's a plus." as a sentence of its own speaks of the sentence before it
_THAT_IS_A_WISH = re.compile(
    rf"\W*{_THAT} (?:strongly )?(?:preferred|optional|desirable|beneficial|not required|"
    rf"an? {_SIZE}?(?:plus|bonus|advantage|asset))\W*", re.I)  # fmt: skip
_HARD = re.compile(r"\b(?:must|required|only|have to|need to|mandatory)\b", re.I)
_FORWARD = re.compile(r"ideally|preferabl[ey]", re.I)  # speaks of what follows it
# Words that put a condition to the applicant whatever follows; "students" alone may be part of a
# list of people who are all only preferred.
_STATES = re.compile(r"\b(?:must|required|requires?|only|pursuing|enrol?led|seeking|looking for|"
                     r"studying|you are|you['’]re|currently|need to|have to|minimum|"
                     r"at least)\b", re.I)  # fmt: skip
_JOINT = re.compile(r"[,;]|\b(?:and|with)\b|[–—]|\s-\s", re.I)
# where a condition starts again after a wish: "German is a plus, and a PhD is required"
_AGAIN_WORDS = r"must|required|only|have to|need to|currently|enrol?led at"
_AGAIN = re.compile(rf"^(?=[^,]{{0,30}}\bmust\b)|(?:[,;]|\band\b|[–—]|\s-\s)"
                    rf"(?=[^,;]{{0,60}}\b(?:{_AGAIN_WORDS}|pursuing|enrol?led|you are|"
                    r"you['’]re|seeking|looking for|"
                    r"minimum)\b)", re.I)  # fmt: skip
# "Ideally a CS major, pursuing a PhD" goes on with the wish
_AGAIN_FORWARD = re.compile(rf"^(?=[^,]{{0,30}}\bmust\b)|(?:[,;]|\band\b|[–—]|\s-\s)"
                            rf"(?=[^,;]{{0,60}}\b(?:{_AGAIN_WORDS})\b)", re.I)
# "Undergraduates need not apply" does not open the job to them.
_BARRED = re.compile(r"\b(?:undergrad\w*|bachelor\S*(?: students?)?)\s+(?:students?\s+)?"
                     r"(?:(?:are|is|will|may|need)\s+)?(?:not|cannot|can['’]t|won['’]t)\b",
                     re.I)  # fmt: skip
_ROUTE = re.compile(
    rf"{_EXPERIENCE}|\bor\b[^.;]{{0,20}}\bself-taught\b|"
    r"\bor recent(?:ly)? grad\w+|\b(?:will|may) (?:also )?(?:be )?consider(?:ed)?\b|"
    r"\b(?:undergrad\w*|BS|seniors?) welcome\b", re.I)  # fmt: skip
_YEARS = re.compile(r"\b(?:juniors?|seniors?|sophomores?|undergrad\w*|graduates?)\b", re.I)
# "experience in Python or equivalent experience in R" is about the skill, not about the degree
_SKILL = re.compile(r"\b(?:experience|knowledge|proficien\w+|familiar\w*|skills?|expertise|"
                    r"coursework)\b", re.I)  # fmt: skip
# an invitation to more people, in a sentence of its own
_INVITES = re.compile(
    r"\b(?:undergrad\w*|bachelor\S*|master['’]?s|ph\.?d|graduates?|seniors?)\b[^.;]{0,90}"
    r"\b(?:encouraged to apply|welcome to apply|also (?:\w+ )?(?:encouraged|welcome|invited|"
    r"considered))\b|\bconsider (?:exceptional |strong )?(?:non-?\s?ph\.?d|undergrad\w*)", re.I)
# "Nice to have", "What would be a plus:"; not the bare line "Good English is a plus".
_WISHES = re.compile(r"^(?:preferred|nice|bonus|good to have|desir|optional|ideally)|:$", re.I)
_HEADING = re.compile(r"^(?:[^.;]{2,70}:|[\w&'’/-]+(?:\s+[\w&'’/-]+){0,5})$")
_OFFERS_VISA = re.compile(
    r"(?:visa|immigration|relocation and visa) (?:sponsorship|support)[^.\n]{0,40}"
    r"\b(?:available|provided|offered)|"
    r"\b(?:we|will|can|do|happy to|able to) (?:also )?(?:provide |offer )?sponsor(?:ship)?\b"
    r"[^.\n]{0,30}\bvisas?\b|"
    r"\b(?:we|will|can) (?:provide|offer) (?:visa|immigration) (?:sponsorship|support)", re.I)
# A quote the extractor filed under work authorization counts only if it speaks of permission,
# residence or status ("Ability to work onsite in Pittsburgh" was filed there and rejected the job).
_PERMISSION = re.compile(
    r"authori[sz]|\bvisas?\b|permit|permission|citizen|resid(?:ent|en[ct])|national|sponsor|"
    r"eligib|right to work|legal|(?:US|U\.S\.) persons?|immigra|clearance|green card",
    re.I)  # fmt: skip
_NO = re.compile(r"\b(not|no|unable|cannot|can't|won't|without)\b", re.I)
# What a posting says about permission to work (e4). Written against the permission sentences of
# 179 public boards; the ones they misread at first are in tests/test_eligibility.py.
_SPONSORS = r"(?:sponsorship|visas?|sponsor(?:ing)?\s+(?:applicants|candidates|this|an?y?|new|"\
            r"work|employment|immigration|international))\b"  # fmt: skip
_REFUSES = re.compile(
    rf"\b(?:not|no|unable|cannot|can['’]t|won['’]t|never|ineligible|without)\b"
    rf"[^.;]{{0,80}}\b{_SPONSORS}|"
    r"\b(?:visa|immigration) sponsorship\b[^.;]{0,40}\b(?:not|unavailable)\b|"
    r"\b(?:permanent|unrestricted|unlimited)\b[^.;]{0,30}\b(?:work )?authori[sz]ation\b|"
    r"\bauthori\w+ to work\b[^.;]{0,60}\b(?:permanent basis|any employer)|"
    r"\bauthority to work\b[^.;]{0,40}\bpermanent basis", re.I)
# "we cannot sponsor every candidate" is not a refusal, and "if you need no visa" is no statement
_NOT_A_REFUSAL = re.compile(
    r"\bguarantee|\bevery\b|\ball (?:candidates|roles)|^if\b|\bwhether\b|\?|"
    r"\bnot (?:a problem|an issue|limited)|\bregardless\b", re.I)  # fmt: skip
_STATUS_WORD = r"(?:U\.?S\.?A?|United States) (?:persons?|citizens?(?:hip)?|nationals?)\b"
_STATUS = re.compile(
    rf"^{_STATUS_WORD}|"
    rf"\b(?:must|only|requires?|required|restricted|limited|need)\b[^.;]{{0,60}}{_STATUS_WORD}|"
    rf"{_STATUS_WORD}[^.;]{{0,80}}\b(?:only|required|requirement)\b|\bcitizens only\b|"
    r"\b(?:must|required to) be an? (?!indian)[\w.]+ (?:citizen|national)\b", re.I)
# "...or be able to obtain an export authorization" leaves a way open
_OTHER_STATUS = re.compile(
    r"\bnon-U|\bor (?:\(2\) )?(?:be |otherwise )*(?:eligible|able to|obtain)", re.I)
_BASED_ONLY = re.compile(
    r"\b(?:based|resident|located) (?:applicants|candidates|students) only\b", re.I)
_REQUIRES = re.compile(
    r"\b(?:authori[sz]ed|eligible|legal(?:ly)? able|permitted) to (?:legally )?work\b|"
    r"\bwork authori[sz]ation\b|\bauthori[sz]ation to work\b|\b(?:legal )?right to work\b|"
    r"\beligibility to work\b|\bauthority to work\b|\bemployment eligibility\b", re.I)
# stated as a condition: "must", or a bullet that starts with it
_MUST = re.compile(r"\b(?:must|required?|requires|need(?:ed)?|only)\b|"
                   r"^\W*(?:legal(?:ly)? |full |existing |valid |current |you[’']re )*"
                   r"(?:authori[sz](?:ed|ation)|right|eligib(?:le|ility)) to work (?:\w+ )?in\b",
                   re.I)
_SOME_ONLY = re.compile(  # said about some jobs or applicants, perhaps not this one
    r"(?:if|for (?:those|candidates|applicants|roles|jobs|positions|U\.?S|UK))\b|"
    r"(?:USA?|U\.S\.|UK)\s*:", re.I)
# notices, forms and questions, not conditions; "able to obtain" leaves a way open
_NOTICE = re.compile(r"e-?verify|\bI-9\b|poster|\?|\bcomply\b|\bprocess your\b|\bobtain|"
                     r"disabilit|equal opportunity|regardless", re.I)  # fmt: skip
_MAY_SPONSOR = re.compile(
    r"\bsponsorship (?:may|might|can|could) be\b|\bguarantee\b[^.;]{0,20}\bvisa|"
    r"\bwe sponsor (?:\w+ )?visas?|"
    r"\b(?:support|assist|help)\w*\b[^.;]{0,40}\bvisas?\b|\bvisas? (?:application )?support|"
    r"\b(?:happy|open|able|willing) to sponsor|"
    r"\b(?:requir|need)\w* (?:a )?visa\w*[^.;]{0,20}\bwelcome|"
    r"\bwelcome\b[^.;]{0,40}\bvisa|\b(?:get|secure)\b[^.;]{0,20}\bvisa\b|^visa sponsorship\W*$|"
    r"\b(?:along with|as well as|and) visa sponsorship\b|\bsponsorship\b[^.;]{0,20}\bavailable\b|"
    r"\b(?:offer|provide)s?\b[^.;]{0,30}\b(?:visa|immigration) (?:sponsorship|support)", re.I)
_ELSEWHERE = re.compile(r"\b(?:must|only|required to|need to)\b[^.;]{0,40}\b(?:reside|residents?|"
                        r"live|based|located)\b[^.;]{0,15}\b(?:in|of|within)\b", re.I)  # fmt: skip
# e9: where a remote job is open to, said without a "must": "Remote (Europe)", "can be based
# anywhere in the U.S.", "remote within Canada". A label must end after its places ("Remote (US time
# zones)" is about hours), and prose about the company's own people says nothing about applicants.
_ANY_PLACE = rf"(?:{'|'.join(_PLACES.values())}|north america|EMEA)(?!\w)"
_REMOTE_IN = re.compile(
    rf"\bremote\s*[(,:–—-]\s*(?:the\s+)?{_ANY_PLACE}"
    rf"(?:\s*(?:,|/|&|\bor\b|\band\b)\s*(?:the\s+)?{_ANY_PLACE})*(?:\s*-?\s*(?:only|based))?"
    r"\s*(?:[).;|]|$)|"
    r"(?:\b(?:based|located|living|live|work(?:ing)?)\s+(?:remotely\s+)?(?:from\s+)?"
    r"anywhere\s+(?:in|within|across)|"
    r"\bremote(?:ly)?\s*,?\s+(?:from\s+)?(?:anywhere\s+)?(?:only\s+)?(?:in|within))\s+(?:the\s+)?"
    rf"{_ANY_PLACE}(?!\s+(?:time|hours|eastern|pacific|central|business))", re.I)
_OWN_PEOPLE = re.compile(r"\b(?:our|we|teams?|employees|colleagues|customers|clients|users|"
                         r"offices?)\b", re.I)  # fmt: skip
_WORLDWIDE = re.compile(r"\b(?:global(?:ly)?|worldwide|world|international(?:ly)?|asia|apac|"
                        r"any(?:where)? country|other countries|outside)\b", re.I)  # fmt: skip
_CGPA = re.compile(r"\bc?\.?gpa\b(?=.*\d)|\d[^.;]{0,12}\bc?gpa\b", re.I)
_BRANCH_ONLY = re.compile(r"\bbranch(?:es)?\s+only\b|\bonly\b[^.;]{0,40}\bbranch(?:es)?\b", re.I)
_STARTS = re.compile(r"\bfull[- ]time (?:start|role|job|position)", re.I)
_YEAR_CUE = re.compile(r"\b(graduat\w*|class of|batch|pass(?:ing)?[- ]?out)\b", re.I)

# Rules whose reading is strong but not certain: the posting leaves a way out or was inferred from.
Status = Literal["eligible", "ineligible", "likely_ineligible", "permission_unconfirmed", "unknown"]
LIKELY = frozenset({"work_authorization", "graduation_inferred", "branch_only"})
# Rules about permission to work only: everything else can be met while these are open.
PERMISSION = frozenset({"location", "visa_offered", "visa_possible", "permission_unclear"})


@dataclass
class Reason:
    rule: str
    verdict: str
    reason: str
    quote: str | None = None


@dataclass
class Eligibility:
    verdict: str
    reasons: list[Reason]
    is_research: bool

    def reasons_dicts(self) -> list[dict]:
        return [asdict(r) for r in self.reasons]


def status(verdict: str, reasons: list[dict]) -> Status:
    """The five answers the stored reasons give. "ineligible" needs a stated condition that is
    failed; one that is only read or inferred is "likely_ineligible"."""
    failed = {r["rule"] for r in reasons if r["verdict"] == "INELIGIBLE"}
    unsure = {r["rule"] for r in reasons if r["verdict"] == "UNCERTAIN"}
    if failed - LIKELY:
        return "ineligible"
    if failed or unsure & LIKELY:
        return "likely_ineligible"
    if verdict == "ELIGIBLE":
        return "eligible"
    return "permission_unconfirmed" if unsure and unsure <= PERMISSION else "unknown"


def _year_quote(jd_text: str, years: list[int], cue: re.Pattern[str]) -> str | None:
    """The sentence that names one of these years together with the cue. A bare year is no
    evidence: "Summer 2027 internship" once passed for a graduation year."""
    return next((s for s in jd_rules._sentences(jd_text) if cue.search(s)
                 and any(str(y) in s for y in years)
                 and not re.search(r"\bapply (?:to|for)\b", s, re.I)), None)  # fmt: skip


def permission(jd_text: str, filed: list[str]) -> Reason | None:
    """What the posting says about permission to work outside the home country. `filed`: quotes the
    extractor put under work authorization. None: it says nothing."""
    own = [s for s in jd_rules._sentences(jd_text) if not jd_rules.EXPORT_CONTROL.search(s)]
    filed = [q for q in filed if not jd_rules.EXPORT_CONTROL.search(q) and _PERMISSION.search(q)]
    every = [*filed, *(s for s in own if not any(s in q for q in filed))]

    def first(test, among=every) -> str | None:  # noqa: ANN001
        return next((s for s in among if test(s)), None)

    offer = visa_offer(jd_text)
    refusals = [s for s in every if _REFUSES.search(s) and not _NOT_A_REFUSAL.search(s)
                and not _SOME_ONLY.match(s)]
    refusal = refusals[0] if refusals else None
    maybe = next((s for s in own if _MAY_SPONSOR.search(s) and s not in refusals), None)
    if refusal and (offer or maybe):
        return Reason("permission_unclear", "UNCERTAIN", "one sentence rules out visa sponsorship "
                      "and another offers it", refusal)  # fmt: skip
    if refusal:
        return Reason("no_sponsorship", "INELIGIBLE", "outside your home country, and it rules out "
                      "applicants who need sponsorship", refusal)  # fmt: skip
    if q := first(_BASED_ONLY.search):
        return Reason("applicant_location", "INELIGIBLE", "takes only applicants based there", q)
    if q := first(lambda s: _STATUS.search(s) and not _OTHER_STATUS.search(s)):
        return Reason("legal_status", "INELIGIBLE", "asks for a citizenship or residence status "
                      "that nothing on file shows", q)  # fmt: skip
    if offer:
        return Reason("visa_offered", "UNCERTAIN", "outside your home country, but it offers "
                      "visa sponsorship: check that it covers interns", offer)  # fmt: skip
    if maybe:
        return Reason("visa_possible", "UNCERTAIN", "outside your home country; the posting "
                      "speaks of sponsorship or visa help but promises nothing", maybe)  # fmt: skip
    asks = [s for s in every if _REQUIRES.search(s) and not _NOTICE.search(s)]
    q = first(lambda s: s in filed or _MUST.search(s) and not _SOME_ONLY.match(s), asks)
    if q:
        return Reason("work_authorization", "INELIGIBLE", "asks for permission to work outside "
                      "your home country; nothing on file shows you have it, and the posting does "
                      "not say whether it sponsors", q)  # fmt: skip
    if filed:
        return Reason("permission_unclear", "UNCERTAIN", "the posting speaks of permission to "
                      "work, but states no clear condition", filed[0])  # fmt: skip
    return None


def _when(month: str | None, season: str | None, year: str) -> tuple[int, int]:
    """First and last month a date can mean, as months since year 0."""
    if month:
        a = b = _MONTHS.index(month[:3].lower()) + 1
    else:
        a, b = _SEASONS[season.lower()] if season else (1, 12)
    return int(year) * 12 + a, int(year) * 12 + b


def _show(m: int) -> str:
    y, mo = divmod(m - 1, 12)
    return f"{_MONTHS[mo].title()} {y}"


def graduation(jd_text: str, year: int, month: int) -> Reason | None:
    """The JD's own graduation window against the candidate's month. None: no date is stated."""
    mine = year * 12 + month
    for s in jd_rules._sentences(jd_text):
        g = _GRADUATE.search(s)
        # "If you graduate in 2027, apply to the full-time role" is not a condition of this one
        if g is None or re.search(r"\bapply (?:to|for)\b", s, re.I):
            continue
        near = [d for d in _DATE.finditer(s) if not _JOB_DATE.match(s, d.end())]
        dates = [d for d in near if d.start() >= g.end()] or [
            d for d in near if g.start() - d.end() <= 25]  # fmt: skip
        if not dates:
            continue
        spans = [_when(*d.groups()) for d in dates]
        lo: float = min(a for a, _ in spans)
        hi: float = max(b for _, b in spans)
        lead = s[max(0, dates[0].start() - 25) : dates[0].start()]
        if re.search(r"\bbefore\s*(?:the\s*)?$", lead, re.I):
            lo, hi = float("-inf"), spans[0][0] - 1
        elif re.search(r"\b(?:by|until|no later than)\s*(?:the\s*)?(?:end of\s*)?$", lead, re.I):
            lo = float("-inf")
        if re.search(r"\b(?:or|and) (?:later|after|beyond)\b|\bonwards?\b", s[dates[-1].end() :]
                     ) or re.search(r"\b(?:after|from)\s*$", lead, re.I):  # fmt: skip
            hi = float("inf")
        window = (f"{_show(int(lo)) if lo > 0 else 'any time'} to "
                  f"{_show(int(hi)) if hi != float('inf') else 'any time'}")  # fmt: skip
        me = f"you graduate in {_show(mine)}"
        if lo <= mine <= hi:
            return Reason("graduation_year", "ELIGIBLE", f"accepts {window}; {me}", s)
        off = int(min(abs(mine - lo), abs(mine - hi)))
        if off == 1:  # stated and not met, but close enough that only the employer can say
            why = f"accepts {window}; {me}, one month outside: ask the employer"
            return Reason("graduation_window", "UNCERTAIN", why, s)
        return Reason("graduation_year", "INELIGIBLE", f"accepts {window}; {me}", s)
    return None


def studies(jd_text: str, home_country: str) -> list[Reason]:
    """Degree level and country of enrolment, when the JD limits them."""
    out: dict[str, Reason] = {}
    asked: dict[str, str] = {}
    clauses, optional = _asked(jd_text)
    wished = {s for _, s in optional}
    routes = _other_routes(clauses)
    for clause, _, s in clauses:
        asked[s] = f"{asked.get(s, '')} {clause}"
    for s in jd_rules._sentences(jd_text):
        wish = _OPTIONAL.search(s)  # then never a rejection
        # what a preference covers is not asked for; the rest of the sentence still is
        text = asked.get(s, "") if wish or s in wished else s
        if not _STUDIES.search(text):
            continue
        if "degree_level" not in out and _HIGHER.search(text) and not _LOWER.search(
                text) and re.search(r"\b(degree|program|student|ph\.?\s?d|candidate|pursuing)\b",
                                    text, re.I):  # fmt: skip
            also = any(_LOWER.search(x) and _STUDIES.search(x)
                       for x in jd_rules._sentences(jd_text))
            other = _OTHER_ROUTE.search(s) or any(map(_OTHER_ROUTE.search, routes.get(s, ())))
            out["degree_level"] = Reason(
                "degree_level", "UNCERTAIN" if also or other or wish else "INELIGIBLE",
                "names only postgraduate degrees"
                + (" here, but another sentence names a bachelor's" if also
                   else "; it also names another route" if other
                   else "; the same sentence states a preference" if wish else ""), s)  # fmt: skip
        if "enrolment" in out or home_country.lower() in s.lower():
            continue
        for place, pat in _PLACES.items():
            in_place = (rf"\b{_SCHOOL}\b[^.;\n]{{0,25}}\b(?:in|within|across)\s+(?:the\s+)?"
                        rf"(?:{pat})(?!\w)|(?<!\w)(?:{pat})\s+(?:\w+\s+)?{_SCHOOL}\b")  # fmt: skip
            if re.search(in_place, text, re.I):
                other = (_OTHER_ROUTE.search(s) or re.search(r"\bor equivalent\b", s, re.I)
                         or any(map(_OTHER_ROUTE.search, routes.get(s, ()))))  # fmt: skip
                out["enrolment"] = Reason(
                    "enrolment", "UNCERTAIN" if other or wish else "INELIGIBLE",
                    f"asks for a student of a university in {place}"
                    + ("; it also names another route" if other else ""), s)  # fmt: skip
                break
    return list(out.values())


def _wish_start(before: str, after: str, nearest: bool = False) -> int:
    """Where the phrase that a wish speaks of begins, in the words before the wish. It is the last
    phrase, or the whole list that phrase ends ("statistics, or a related field"), and never reaches
    over a condition. 0: all of it is the wish. `nearest`: the last phrase only, for "not required",
    which more often speaks of experience or a cover letter than of a whole list."""
    joints = list(_JOINT.finditer(before))
    in_list = False
    for i in range(len(joints) - 1, -1, -1):
        j = joints[i]
        head, tail = before[: j.start()], before[j.end() :]
        left = before[joints[i - 1].end() if i else 0 : j.start()]
        people = _FIRM.search(head)
        if not re.search(r"\w", tail):  # "Must be a senior, preferred majors: physics"
            if people and re.match(r"\W*(?!but\b|not\b|for\b)\w", after, re.I):
                return j.end()
            continue
        if re.fullmatch(rf"\W*{_THAT}\W*", tail, re.I):
            if re.match(r"\W*(?:if|when|for|to|that)\b", after, re.I):
                return j.end()  # "it's a plus if you know Go"
            # "if you are pursuing a PhD, that is a plus": all of the "if", and no condition
            said = list(re.finditer(r"\b(?:if|should you|when)\b", head, re.I))
            if said:
                return said[-1].start()
            if _HARD.search(head):
                return j.end()
            continue
        if not re.match(r"[,;]|and|with", j[0], re.I):
            return j.end()  # a dash
        if re.match(r"and|with", j[0], re.I) or re.match(r"\s*(?:and|or)\b", tail, re.I):
            if not re.search(r"\w", left):
                continue  # ", with": the comma decides
            closed = re.match(r"\s*(?:and|or)\b", left, re.I) and _STATES.search(head)
            if _STATES.search(left) or closed:
                return j.end()
            in_list = True
        elif nearest or _STATES.search(left if in_list else head) or (
                people and not in_list and not _FIRM.search(tail)):  # fmt: skip
            return j.end()
    return 0


def _part_wishes(clause: str) -> tuple[list[str], list[str]]:
    """(what a clause asks for, what it only wishes for, wish word included). "Ideally" speaks of
    what follows it, "a plus" and "preferred" of the phrase before them."""
    m = _WISH.search(clause)
    if not m:
        return [clause], []
    before, after = clause[: m.start()], clause[m.end() :]
    forward = bool(_FORWARD.match(m[0]) and re.search(r"\w", after))
    skip = len(after) - len(after.lstrip(" ,")) if forward else 0  # "Ideally, you are ..."
    again = (_AGAIN_FORWARD if forward else _AGAIN).search(after[skip:])
    end = m.end() + skip + again.start() if again else len(clause)
    nearest = bool(re.match(_NOT_NEEDED, m[0], re.I))
    start = m.start() if forward else _wish_start(before, after, nearest)
    kept = clause[:start]
    more, wished = _part_wishes(clause[m.end() + skip + again.end() :]) if again else ([], [])
    return ([x for x in (kept, *more) if re.search(r"\w", x)],
            [clause[start:end].strip(" ,;.–—-"), *wished])  # fmt: skip


def _asked(jd_text: str) -> tuple[list[tuple[str, str, str]], list[tuple[str, str]]]:
    """What the posting asks for, as (clause, all that is asked for up to the next semicolon,
    sentence), and what it calls optional, by word or by the heading above it ("Nice to have:"),
    as (clause, sentence)."""
    asked, optional, wishes = [], [], False
    for line in jd_text.split("\n"):
        text = line.strip(" \t#*_•")
        if not text:
            continue
        if _HEADING.match(text) and not line.lstrip().startswith(("-", "*", "•")):
            wishes = bool(_WISH.search(text) and _WISHES.search(text))
            if wishes:
                continue
        sentences = jd_rules._sentences(line)
        for s, then in zip(sentences, [*sentences[1:], ""], strict=False):
            named = _THAT_IS_A_WISH.fullmatch(then) and not _HARD.search(s)
            if named or wishes and not re.search(r"\bmust\b|(?<!not )\brequired\b", s, re.I):
                optional.append((s[:600], s))
                continue
            # in pieces: the patterns take minutes on one line of 60,000 characters
            for part in (w for x in re.split(r";(?!\s*or\b)", s) for w in textwrap.wrap(x, 600)):
                plain = _WISH_IN_BRACKETS.sub(" preferred", part)
                split = [_part_wishes(c) for c in re.split(r"\bbut\b|\(|\)", plain) if c.strip()]
                left = " ".join(c for kept, _ in split for c in kept)
                asked += [(c.strip(), left, s) for kept, _ in split for c in kept]
                optional += [(w, s) for _, wished in split for w in wished]
    return asked, optional


def _kinds(clause: str, part: str) -> list[int]:
    """Which conditions of `_UNREAD` a clause puts to the applicant, the most restrictive first."""
    clause = _SERVED.sub(" ", clause)
    if _NOT_ASKED.search(clause) or (_PAY.search(clause) and not _FIRM.search(clause)):
        return []
    found = []
    for i, (pat, why) in enumerate(_UNREAD):
        if not pat.search(clause):
            continue
        if why == "names a postgraduate degree" and _LOWER.search(part) and not (
                _BARRED.search(part)):  # fmt: skip
            continue  # "bachelor's or master's"
        if why == "asks for a degree already completed" and re.search(
                r"(?:pursuing|\benrol?led|\bstudents?|\bin the process|\bworking towards?|"
                r"\bundergrad\w* or|juniors?|seniors?)\b",
                clause, re.I):  # fmt: skip
            continue  # "pursuing or recently completed"
        if why == "ties the job to a dissertation or thesis" and _THESIS_OFFER.search(clause) and (
                not _THESIS_NEEDED.search(clause)):  # fmt: skip
            continue
        if why == "names a year of study" and re.search(r"\b20[2-3]\d\b|\bideal for\b", clause,
                                                        re.I):  # fmt: skip
            continue  # the graduation rule reads the date
        found.append(i)
    if not found and (m := _PURSUES.search(clause)) and not (
            _STUDY_WORDS.search(m[1]) or _LOWER.search(m[1]) or _HIGHER.search(m[1])):
        found.append(len(_UNREAD))
    return found


def _routes(part: str) -> list[str]:
    """The other ways in that one part of a sentence names, in its own words."""
    out = []
    for m in _ROUTE.finditer(part):
        before, end = part[: m.start()], re.search(r"[,;.]|$", part[m.end() :]).start()
        start = before.rfind(";") + 1
        if re.match(r"or\b", m[0], re.I):
            if _SKILL.search(before[max(before.rfind(",") + 1, start) :]):
                continue
            start = m.start()
        way = " ".join(part[start : m.end() + end].split())
        if start != m.start() and (re.search(r"\b(?:only|not|no|must)\b", way, re.I) or not (
                _HIGHER.search(way) or _LOWER.search(way) or _YEARS.search(way))):  # fmt: skip
            continue  # "only applicants with a work permit will be considered"
        out.append(re.sub(r" (?:from|of|in|with|to)$", "", way))
    return out


def _other_routes(asked: list[tuple[str, str, str]]) -> dict[str, dict[str, str]]:
    """sentence that speaks of studies -> {other way in: the sentence naming it}. That is the same
    sentence, or the next one when it goes on with "Or ..."."""
    out: dict[str, dict[str, str]] = {}
    last = current = None  # the sentence before, if it speaks of studies; the present one
    studied = False
    for clause, left, s in asked:
        if s != current:
            last, current, studied = (current if studied else None), s, False
        own = _HIGHER.search(left) or _LOWER.search(left) or _kinds(clause, left)
        studied = studied or bool(own)
        to = s if own else last if last and re.match(r"\W*or\b", s, re.I) else None
        if to:
            for way in _routes(left):
                out.setdefault(to, {})[way] = s
    return out


def unread_studies(jd_text: str) -> list[Reason]:
    """Every education condition that `studies` could not decide, the most restrictive first. Always
    UNCERTAIN: it says that the posting asks for something, not that the candidate lacks it."""
    found: dict[str, set[int]] = {}
    asked = _asked(jd_text)[0]
    routes = _other_routes(asked)
    for clause, part, s in asked:
        if (kinds := _kinds(clause, part)) and not _BIOGRAPHY.search(s):
            found.setdefault(s, set()).update(kinds)
    names = [why for _, why in _UNREAD] + ["names studies no rule recognises"]

    def strict(s: str) -> tuple:
        phd = re.search(r"\bph\.?\s?d\b|\bdoctor", s, re.I) and not re.search(r"\bmaster", s, re.I)
        return min(found[s]), s in routes or len(found[s]) > 1, not phd

    # shortcut: ten sentences at most; a real posting has three or four
    return [Reason("education_unclear", "UNCERTAIN",
                   " and ".join(names[i] for i in sorted(found[s]))
                   + ("; it also names another route" if s in routes else "")
                   + "; no rule can tell whether you qualify", s)
            for s in sorted(found, key=strict)[:10]]  # fmt: skip


def education_notes(jd_text: str) -> list[tuple[str, str]]:
    """(what it is, sentence) for what the posting says about studies without asking for it. Shown
    beside the conditions, and never part of the verdict. A sentence that also holds a condition is
    named by the words that are the preference or the other route."""
    asked, optional = _asked(jd_text)
    out = [("another route the posting names", s) for s in jd_rules._sentences(jd_text)
           if _INVITES.search(s[:600])]  # fmt: skip
    invited = {s for _, s in out}
    for ways in _other_routes(asked).values():
        out += [(f"another route the posting names: “{way}”", s) for way, s in ways.items()]
    for phrase, s in optional:
        about = any(pat.search(phrase) for pat, _ in _UNREAD) or (
            _YEARS.search(phrase) and any(pat.search(s) for pat, _ in _UNREAD))  # fmt: skip
        if s not in invited and about:
            whole = len(phrase) >= len(s.strip(" .")) or phrase not in s
            out.append(("states a preference about studies, which is not a requirement" if whole
                        else f"only a preference: “{phrase}”", s))  # fmt: skip
    return list(dict.fromkeys(out))[:10]


def visa_offer(jd_text: str) -> str | None:
    """A plain offer: not "may be available", and not one made for full-time staff."""
    return next((s for s in jd_rules._sentences(jd_text) if _OFFERS_VISA.search(s)
                 and not _NO.search(s) and not re.search(r"full[- ]time|\bmay\b|\bmight\b", s,
                                                         re.I)), None)  # fmt: skip


def evaluate(
    *,
    title: str,
    location: str,
    jd_text: str,
    ex: JdExtractOutput | None,
    grad_year: int,
    grad_month: int = 6,
    home_country: str = "India",
) -> Eligibility:
    out: list[Reason] = []
    add = out.append

    # 1. programme the owner can't join (title says PhD / MBA / High School)
    deg = roles.degree_only_title(title)
    if deg:
        add(Reason("degree_program", "INELIGIBLE", f"title is for {deg} students", title))

    # 2. location + work authorization
    locs = " | ".join([location, *(ex.locations if ex else [])])
    in_home = roles.is_india(locs) if home_country == "India" else home_country in locs
    remote = roles.is_remote_unspecified(locs)
    # The extractor files "anywhere in the U.S." as a location, so the posting's own field counts.
    listed_remote = remote or not in_home and roles.is_remote_unspecified(location)
    where = [s for s in jd_rules._sentences(jd_text) if _ELSEWHERE.search(s)
             and home_country.lower() not in s.lower()] if listed_remote else []  # fmt: skip
    own = jd_rules._sentences(jd_text)
    if listed_remote and not any("remote" in s.lower() and roles.is_india(s) for s in own):
        where += [s for s in own if _REMOTE_IN.search(s) and not (
            _WORLDWIDE.search(s) or _OWN_PEOPLE.search(s) or _OPTIONAL.search(s))]  # fmt: skip
    if in_home:
        add(Reason("location", "ELIGIBLE", f"located in {home_country}"))
    elif abroad := listed_remote and next((s for s in where if re.search(
            rf"(?<!\w){_ANY_PLACE}", s, re.I)), None):  # fmt: skip
        add(Reason("applicant_location", "INELIGIBLE", "remote, but only from another country",
                   abroad))  # fmt: skip
    elif said := permission(jd_text, ex.work_authorization if ex else []):
        add(said)
    elif remote:
        add(Reason("location", "UNCERTAIN", "remote; check which countries can apply",
                   where[0] if where else None))  # fmt: skip
    else:
        add(
            Reason(
                "location",
                "UNCERTAIN",
                f"outside {home_country} ({location or 'location not stated'}); "
                "work authorization not stated - check before applying",
            )
        )

    # 3. graduation window: the JD's own sentence first, then the extractor's years
    years = ex.graduation_years if ex else []
    window = graduation(jd_text, grad_year, grad_month)
    if window and window.verdict == "INELIGIBLE" and grad_year in years:
        window.verdict = "UNCERTAIN"  # two readings of one JD disagree: the owner decides
        window.reason += f"; but {grad_year} was also read as accepted - check"
    if window:
        add(window)
    elif years and (q := _year_quote(jd_text, years, _YEAR_CUE)):
        ok = grad_year in years
        add(Reason("graduation_year", "ELIGIBLE" if ok else "INELIGIBLE", f"{grad_year} is accepted"
                   if ok else f"accepts graduation years {years}, not {grad_year}", q))  # fmt: skip
    elif years and grad_year not in years and (q := _year_quote(jd_text, years, _STARTS)):
        add(Reason("graduation_inferred", "UNCERTAIN", f"no graduation date is stated, but this "
                   f"suggests {years[0]}; you graduate in {grad_year}", q))  # fmt: skip
    else:  # including years the extractor returned that no sentence supports
        add(Reason("graduation_year", "UNCERTAIN", "graduation year not stated - check"))
    limits = studies(jd_text, home_country)
    out += limits
    quoted = {r.quote for r in limits}
    out += [r for r in unread_studies(jd_text) if r.quote not in quoted]

    # 4. branch / degree restriction, CGPA: never decided against the owner
    if q := next((s for s in own if _CGPA.search(s) and not _OPTIONAL.search(s)), None):
        add(Reason("cgpa", "UNCERTAIN", "asks for a minimum CGPA; compare it with yours", q))
    named_only = next((s for s in own if _BRANCH_ONLY.search(s)), None)
    if named_only:
        add(Reason("branch_only", "UNCERTAIN", "takes only named branches; yours is PIE",
                   named_only))  # fmt: skip
    for q in ex.degree_requirements if ex and not named_only else []:
        if _BRANCH.search(q):
            add(Reason("branch", "UNCERTAIN", "degree field named; owner's branch is PIE", q))
            break

    # 5. export control: extractor quotes, plus a regex backstop over the raw JD
    quotes = list(ex.export_control) if ex else []
    quotes += [s for s in jd_rules.export_control_sentences(jd_text) if s not in quotes]
    if quotes:
        add(Reason("export_control", "UNCERTAIN", "export-control / technology-access clause",
                   quotes[0]))  # fmt: skip

    # 6. season
    if _NON_SUMMER.search(title) and not _SUMMER.search(title):
        m = _NON_SUMMER.search(title)
        add(Reason("season", "UNCERTAIN", f"title says {m.group(0)}, target is summer", title))

    # Title only: the extractor's is_research_role marked "Machine Learning Engineer Intern"
    # (Coinbase, live run) as research; hiding a real engineering role on a model's guess costs
    # more than showing a research one.
    research = bool(re.search(r"\bresearch", title, re.I))
    verdict = max((r.verdict for r in out), key=_ORDER.__getitem__, default="UNCERTAIN")
    return Eligibility(verdict, out, research)
