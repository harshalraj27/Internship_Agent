"""Public job-board APIs (Greenhouse, Lever, Ashby, Oracle Recruiting, Amazon, Keka): fetch,
snapshot, normalize. Oracle's list has no description, so `detail` reads it for the postings
that are kept.

All are unauthenticated, read-only JSON endpoints that the companies publish for their
own careers pages. Only the board token goes out. Each fetch is saved gzipped under
data/raw/boards/ so a run can be re-checked later without fetching again.
"""

from __future__ import annotations

import gzip
import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.orm import Session

from ia.core.hashing import sha256_hex
from ia.core.models import BoardFetch, utcnow
from ia.opportunities import dates, roles
from ia.opportunities.web import html_to_text

URLS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{token}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{token}",
    # token "<host>/<site>", e.g. "jpmc.fa.oraclecloud.com/CX_1001"
    "oracle": "https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
              "?onlyData=true&expand=requisitionList.secondaryLocations&finder=findReqs;"
              "siteNumber={site},limit=200,offset={offset},keyword=%22intern%22,"
              "sortBy=POSTING_DATES_DESC",
    # token: country code, e.g. "IND"
    "amazon": "https://www.amazon.jobs/en/search.json?base_query=intern"
              "&normalized_country_code%5B%5D={token}&result_limit=100&sort=recent",
    # token "<company>/<portal id>"; Keka's robots.txt allows /careers/ and nothing else
    "keka": "https://{host}.keka.com/careers/api/embedjobs/default/active/{portal}",
}  # fmt: skip
ORACLE_DETAIL = ("https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails"
                 "?expand=all&onlyData=true&finder=ById;Id=%22{id}%22,siteNumber={site}")
ORACLE_JOB = "https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{id}"
KEKA_JOB = "https://{host}.keka.com/careers/jobdetails/{id}"
ORACLE_PAGES = 5  # 200 postings each; "intern" also matches "international"


@dataclass
class Posting:
    source: str  # greenhouse | lever | ashby | oracle | amazon | keka
    external_id: str
    title: str
    location: str
    url: str | None
    employment_type: str = ""
    text: str = ""  # plain-text JD
    extra_locations: list[str] = field(default_factory=list)
    posted_on: date | None = None
    deadline: date | None = None

    @property
    def all_locations(self) -> str:
        return " | ".join([self.location, *self.extra_locations])

    @property
    def india(self) -> bool:
        return roles.is_india(self.all_locations)

    @property
    def intern(self) -> bool:
        return roles.is_intern(self.title, self.employment_type)

    @property
    def family(self) -> str:
        return roles.classify(self.title)


# ------------------------------------------------------------------------------ normalize


def _greenhouse(data: dict[str, Any]) -> list[Posting]:
    out = []
    for j in data.get("jobs", []):
        text, _ = html_to_text(j.get("content") or "")
        out.append(
            Posting(
                source="greenhouse",
                external_id=str(j["id"]),
                title=(j.get("title") or "").strip(),
                location=((j.get("location") or {}).get("name") or "").strip(),
                url=j.get("absolute_url"),
                text=text,
                extra_locations=[
                    o.get("name", "") for o in j.get("offices") or [] if o.get("name")
                ],
                posted_on=dates.parse(j.get("first_published")),
                deadline=dates.parse(j.get("application_deadline")),
            )
        )
    return out


def _lever(data: list[dict[str, Any]]) -> list[Posting]:
    out = []
    for j in data:
        cats = j.get("categories") or {}
        parts = [j.get("descriptionPlain") or ""]
        for lst in j.get("lists") or []:
            items, _ = html_to_text(lst.get("content") or "")
            parts.append(f"{lst.get('text', '')}\n{items}")
        parts.append(j.get("additionalPlain") or "")
        out.append(
            Posting(
                source="lever",
                external_id=str(j["id"]),
                title=(j.get("text") or "").strip(),
                location=(cats.get("location") or "").strip(),
                url=j.get("hostedUrl"),
                employment_type=cats.get("commitment") or "",
                text="\n\n".join(p.strip() for p in parts if p and p.strip()),
                extra_locations=[x for x in cats.get("allLocations") or [] if x],
                posted_on=dates.parse(j.get("createdAt")),
            )
        )
    return out


def _ashby(data: dict[str, Any]) -> list[Posting]:
    out = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        out.append(
            Posting(
                source="ashby",
                external_id=str(j["id"]),
                title=(j.get("title") or "").strip(),
                location=(j.get("location") or "").strip(),
                url=j.get("jobUrl"),
                employment_type=j.get("employmentType") or "",
                text=(j.get("descriptionPlain") or "").strip(),
                extra_locations=[
                    s.get("location", "") for s in j.get("secondaryLocations") or [] if s
                ],
                posted_on=dates.parse(j.get("publishedAt")),
            )
        )
    return out


def _oracle(data: dict[str, Any]) -> list[Posting]:
    host, site = data["host"], data["site"]
    out = []
    for j in data["jobs"]:
        jid = str(j["Id"])
        out.append(
            Posting(
                source="oracle",
                external_id=f"{host}/{jid}",  # requisition numbers repeat between companies
                title=(j.get("Title") or "").strip(),
                location=(j.get("PrimaryLocation") or "").strip(),
                url=ORACLE_JOB.format(host=host, site=site, id=jid),
                extra_locations=[
                    x["Name"] for x in j.get("secondaryLocations") or [] if x.get("Name")
                ],
                posted_on=dates.parse(j.get("PostedDate")),
                deadline=dates.parse(j.get("PostingEndDate")),
            )
        )
    return out


def _amazon(data: dict[str, Any]) -> list[Posting]:
    out = []
    for j in data["jobs"]:
        parts = [("", j.get("description")),
                 ("Basic qualifications", j.get("basic_qualifications")),
                 ("Preferred qualifications", j.get("preferred_qualifications"))]  # fmt: skip
        out.append(
            Posting(
                source="amazon",
                external_id=str(j["id_icims"]),
                title=(j.get("title") or "").strip(),
                location=(j.get("normalized_location") or "").strip(),
                url="https://www.amazon.jobs" + j["job_path"],
                text="\n\n".join(f"{h}\n{html_to_text(t)[0]}".strip() for h, t in parts if t),
                posted_on=dates.parse(j.get("posted_date")),
            )
        )
    return out


def _keka(data: dict[str, Any]) -> list[Posting]:
    host = data["host"]
    out = []
    for j in data["jobs"]:
        places = [", ".join(x for x in (p.get("name"), p.get("countryName")) if x)
                  for p in j.get("jobLocations") or []]  # fmt: skip
        out.append(
            Posting(
                source="keka",
                external_id=f"{host}/{j['id']}",
                title=(j.get("title") or "").strip(),
                location=places[0] if places else "",
                url=KEKA_JOB.format(host=host, id=j["id"]),
                text=html_to_text(j.get("description") or "")[0],
                extra_locations=places[1:],
                posted_on=dates.parse(j.get("publishedOn")),
            )
        )
    return out


NORMALIZE = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby, "oracle": _oracle,
             "amazon": _amazon, "keka": _keka}  # fmt: skip


def normalize(kind: str, data: Any) -> list[Posting]:
    return NORMALIZE[kind](data)


# --------------------------------------------------------------------------------- fetch


@dataclass
class FetchResult:
    kind: str
    token: str
    status: str  # ok | partial (list cut off) | http_error | error
    http_status: int | None
    raw: bytes | None
    postings: list[Posting]
    error: str | None = None


def _fetch_oracle(token: str, client: httpx.Client) -> FetchResult:
    host, site = token.split("/", 1)
    jobs: list[dict[str, Any]] = []
    try:
        for page in range(ORACLE_PAGES):
            r = client.get(URLS["oracle"].format(host=host, site=site, offset=page * 200))
            if r.status_code != 200:
                return FetchResult("oracle", token, "http_error", r.status_code, None, [],
                                   f"HTTP {r.status_code}")  # fmt: skip
            item = r.json()["items"][0]
            jobs += item["requisitionList"]
            if len(jobs) >= item["TotalJobsCount"] or not item["requisitionList"]:
                break
        else:
            # A cut-off list must not close the jobs after the cut (scout.close_missing).
            return FetchResult("oracle", token, "partial", 200, *_oracle_raw(host, site, jobs),
                               f"read {len(jobs)} of {item['TotalJobsCount']}")  # fmt: skip
        return FetchResult("oracle", token, "ok", 200, *_oracle_raw(host, site, jobs))
    except httpx.HTTPError as e:
        return FetchResult("oracle", token, "error", None, None, [], type(e).__name__)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as e:
        return FetchResult("oracle", token, "error", 200, None, [], f"bad payload: {e!r}")


def _oracle_raw(host: str, site: str, jobs: list[dict[str, Any]]) -> tuple[bytes, list[Posting]]:
    data = {"host": host, "site": site, "jobs": jobs}
    return json.dumps(data).encode(), _oracle(data)


def oracle_gone(external_id: str, url: str, client: httpx.Client) -> bool:
    """True only when the board answers and no longer has this posting."""
    host, jid = external_id.rsplit("/", 1)
    site = url.split("/sites/")[1].split("/")[0]
    try:
        r = client.get(ORACLE_DETAIL.format(host=host, site=site, id=jid))
        return r.status_code == 200 and not r.json().get("items")
    except (httpx.HTTPError, ValueError):
        return False


def detail(p: Posting, client: httpx.Client) -> Posting:
    """The posting with its description, when the board's list has none. Unchanged on failure."""
    if p.text or p.source != "oracle" or not p.url:
        return p
    host, jid = p.external_id.rsplit("/", 1)
    site = p.url.split("/sites/")[1].split("/")[0]
    try:
        r = client.get(ORACLE_DETAIL.format(host=host, site=site, id=jid))
        j = r.json()["items"][0] if r.status_code == 200 else {}
    except (httpx.HTTPError, ValueError, KeyError, IndexError):
        return p
    parts = [j.get(k) for k in ("ExternalDescriptionStr", "ExternalResponsibilitiesStr",
                                "ExternalQualificationsStr")]  # fmt: skip
    p.text = "\n\n".join(html_to_text(x)[0] for x in parts if x)
    return p


def fetch(kind: str, token: str, client: httpx.Client) -> FetchResult:
    if kind == "oracle":
        return _fetch_oracle(token, client)
    host, _, portal = token.partition("/")
    url = URLS[kind].format(token=token, host=host, portal=portal)
    try:
        r = client.get(url, follow_redirects=True)
    except httpx.HTTPError as e:
        return FetchResult(kind, token, "error", None, None, [], type(e).__name__)
    if r.status_code != 200:
        return FetchResult(
            kind, token, "http_error", r.status_code, None, [], f"HTTP {r.status_code}"
        )
    raw = r.content
    try:
        data = r.json()
        if kind == "keka":  # the list does not say whose it is; the job links need it
            data = {"host": host, "jobs": data}
            raw = json.dumps(data).encode()
        postings = normalize(kind, data)
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return FetchResult(kind, token, "error", 200, raw, [], f"bad payload: {e!r}")
    return FetchResult(kind, token, "ok", 200, raw, postings)


def summarize(postings: list[Posting]) -> dict[str, Any]:
    """Counts kept on every board_fetch row; the speculative signals read these."""
    india = [p for p in postings if p.india]
    interns = [p for p in postings if p.intern]
    return {
        "total": len(postings),
        "india": len(india),
        "interns": [
            {"title": p.title, "location": p.all_locations, "family": p.family} for p in interns
        ],
        "relevant_ft_india": sum(1 for p in india if not p.intern and roles.is_target(p.family)),
        "relevant_ft_india_ids": [
            p.external_id for p in india if not p.intern and roles.is_target(p.family)
        ],
    }


def snapshot(raw: bytes, boards_dir: Path, kind: str, token: str, at: datetime) -> tuple[str, str]:
    """Write the raw response gzipped; returns (path, sha256 of the raw bytes)."""
    boards_dir.mkdir(parents=True, exist_ok=True)
    path = boards_dir / f"{kind}-{token.replace('/', '_')}-{at.strftime('%Y%m%dT%H%M%SZ')}.json.gz"
    path.write_bytes(gzip.compress(raw))
    return str(path), sha256_hex(raw)


def load_snapshot(path: str | Path, kind: str) -> list[Posting]:
    return normalize(kind, json.loads(gzip.decompress(Path(path).read_bytes())))


def record(session: Session, company_id: str, res: FetchResult, boards_dir: Path, *,
           keep_raw: bool = True) -> BoardFetch:  # fmt: skip
    """`keep_raw=False`: don't store the raw response (hundreds of boards a day add up)."""
    now = utcnow()
    path = digest = None
    if keep_raw and res.raw is not None and res.status == "ok":
        path, digest = snapshot(res.raw, boards_dir, res.kind, res.token, now)
    row = BoardFetch(
        company_id=company_id,
        ats_kind=res.kind,
        fetched_at=now,
        status=res.status,
        http_status=res.http_status,
        job_count=len(res.postings),
        snapshot_path=path,
        snapshot_hash=digest,
        summary_json=json.dumps(summarize(res.postings)) if res.status == "ok" else None,
        error=res.error,
    )
    session.add(row)
    return row


def posting_dict(p: Posting) -> dict[str, Any]:
    return asdict(p)
