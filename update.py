"""Builds README.md: a daily list of open tech internships from company career pages.

Uses the public Greenhouse, Lever and Ashby job feeds. No API keys, no installs.
Run it with:  python update.py
"""
import json
import re
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

SITE = "https://straighthire.xyz/?utm_source=github&utm_medium=readme&utm_campaign=internships"
TARGET_YEAR = 2027

FOLDER = Path(__file__).resolve().parent
COMPANIES = FOLDER / "companies.json"
SAVED = FOLDER / "jobs.json"
README = FOLDER / "README.md"

FEEDS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs",
    "lever": "https://api.lever.co/v0/postings/{}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{}",
}

IS_INTERN = re.compile(r"\b(interns?|internships?|co-?ops?)\b", re.I)
# Staff jobs that run internship programs, not internships themselves.
NOT_INTERN = re.compile(r"\b(intern|internship)s? (programs?|recruit\w*)\b", re.I)
YEAR = re.compile(r"\b(20\d\d)\b")

# A title must match IS_TECH and must not match NOT_TECH. Edit these to widen or narrow the list.
IS_TECH = re.compile(
    r"\b(software|swe|sde|developer|development engineer|programm(er|ing)|full[- ]?stack|front[- ]?end|"
    r"back[- ]?end|web|mobile|ios|android|devops|sre|site reliability|platform|infrastructure|cloud|"
    r"distributed systems|computer|computing|compilers?|kernel|linux|database|"
    r"data|analytics|machine learning|deep learning|reinforcement learning|ml|mlops|ai|artificial intelligence|"
    r"genai|llms?|nlp|computer vision|perception|research (engineer|scientist)|applied scien\w+|algorithms?|"
    r"robot\w*|autonomy|autonomous|controls|simulation|slam|motion planning|"
    r"hardware|firmware|embedded|electrical|electronics?|fpga|asic|rtl|vlsi|silicon|soc|pcb|rf|"
    r"analog|mixed[- ]signal|digital design|design verification|physical design|photonics?|semiconductor|chip|gpu|"
    r"cyber\s?security|security|cryptograph\w+|blockchain|quantum|network(ing)?|information technology|it|"
    r"qa|test automation|automation|systems? engineer\w*|solutions? engineer\w*|forward deployed|"
    r"business intelligence|middleware|inference|foundation models?|world models?|agents?|cpu|"
    r"signal integrity|avionics|application engineer|technical|technology|"
    r"engineer(ing)? (intern(ship)?|co-?op)|intern,? engineer(ing)?)\b",
    re.I,
)
NOT_TECH = re.compile(
    r"\b(sales|marketing|recruit\w*|talent|human resources|hr|people (ops|operations)|legal|law|paralegal|"
    r"counsel|accounting|accountant|finance|financial|tax|audit|procurement|supply chain|"
    r"communications|public relations|social media|content|copywriter|journalis\w+|editorial|"
    r"public policy|policy intern|government affairs|customer (success|support|service)|business development|"
    r"graphic design\w*|office|facilities|security (guard|officer)|data entry|"
    r"product manage\w+|product market\w+|mechanical|manufacturing|industrial|materials|"
    r"civil|structural|environmental|chemical|nurs\w+|clinical|construction)\b",
    re.I,
)
# Clearly technical titles stay in even if they mention a word above, such as "Software Engineer, Sales Tools".
SURELY_TECH = re.compile(
    r"\b(software|swe|developer|full[- ]?stack|machine learning|ml|ai engineer\w*|data (scien\w+|engineer\w*|analyst)|"
    r"firmware|embedded|hardware engineer\w*|robotics)\b",
    re.I,
)


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "straighthire-internships"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def day(value):
    """Turns a feed's date (text or milliseconds) into YYYY-MM-DD, or ''."""
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, timezone.utc).strftime("%Y-%m-%d")
    return (value or "")[:10]


def read_feed(system, data):
    """Yields (title, location, url, posted date, marked as intern by employer)."""
    if system == "greenhouse":
        for job in data["jobs"]:
            place = (job.get("location") or {}).get("name")
            yield job["title"], place, job["absolute_url"], day(job.get("first_published")), False
    elif system == "lever":
        for job in data:
            info = job.get("categories") or {}
            marked = bool(IS_INTERN.search(info.get("commitment") or ""))
            yield job["text"], info.get("location"), job["hostedUrl"], day(job.get("createdAt")), marked
    elif system == "ashby":
        for job in data["jobs"]:
            if job.get("isListed") is False:
                continue
            marked = job.get("employmentType") == "Intern"
            yield job["title"], job.get("location"), job["jobUrl"], day(job.get("publishedAt")), marked


def wanted(title, marked):
    if not (marked or IS_INTERN.search(title)) or NOT_INTERN.search(title):
        return False
    if not SURELY_TECH.search(title) and (not IS_TECH.search(title) or NOT_TECH.search(title)):
        return False
    years = [int(year) for year in YEAR.findall(title)]
    return not years or max(years) >= TARGET_YEAR


def download(company):
    """Returns (rows, None) or (None, error) for one company."""
    try:
        slug = urllib.parse.quote(company["slug"], safe="")
        data = fetch(FEEDS[company["system"]].format(slug))
        return list(read_feed(company["system"], data)), None
    except Exception as error:
        return None, error


def collect(companies, saved, today):
    first_seen = {job["url"]: job["posted"] for job in saved}
    jobs, failed = {}, []
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(download, companies))
    for company, (rows, error) in zip(companies, results):
        name = company["name"]
        board = f"{company['system']}/{company['slug']}"
        if error:
            print(f"FAILED  {name} ({board}): {error}")
            failed.append(name)
            # Keep yesterday's jobs so one bad request doesn't empty the list.
            jobs.update({job["url"]: job for job in saved if job.get("board") == board})
            continue
        found = 0
        for title, place, url, posted, marked in rows:
            if wanted(title, marked):
                found += 1
                jobs[url] = {
                    "company": name,
                    "title": title.strip(),
                    "location": (place or "Not listed").strip(),
                    "url": url,
                    "posted": posted or first_seen.get(url) or today,
                    "board": board,
                }
        if found:
            print(f"ok      {name}: {found} tech internships from {len(rows)} jobs")
    ordered = sorted(jobs.values(), key=lambda job: (job["company"].lower(), job["title"]))
    ordered.sort(key=lambda job: job["posted"], reverse=True)
    return ordered, failed


def cell(text):
    text = re.sub(r"\s+", " ", text)
    return text.replace("<", "&lt;").replace("|", "\\|").replace("[", "\\[").replace("]", "\\]")


def build_readme(jobs, company_count, today):
    lines = [
        f"# {TARGET_YEAR} Tech Internships, Updated Daily",
        "",
        "Open internships in software, data, AI, security, IT, hardware and robotics, pulled straight from company career pages. "
        "Every link goes to the employer's own posting.",
        "",
        f"**{len(jobs)} open tech internships** from {company_count} career pages checked. Last updated {today}.",
        "",
        f"**[Get matched to more roles on StraightHire]({SITE})** (made by the same person as this list)",
        "",
        "Star this repo to find it again.",
        "",
        "| Company | Role | Location | Posted | Apply |",
        "| --- | --- | --- | --- | --- |",
    ]
    for job in jobs:
        url = job["url"].replace(")", "%29").replace("|", "%7C").replace(" ", "%20")
        lines.append(
            f"| {cell(job['company'])} | {cell(job['title'])} | {cell(job['location'])} "
            f"| {job['posted']} | [Apply]({url}) |"
        )
    lines += [
        "",
        "## Good to know",
        "",
        f"- Roles labeled with a year before {TARGET_YEAR} are left out. "
        "If a title has no year, check the posting for dates.",
        "- Missing a company? Open an issue with a link to its careers page.",
        "",
    ]
    return "\n".join(lines)


def main():
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    companies = json.loads(COMPANIES.read_text(encoding="utf-8"))
    saved = json.loads(SAVED.read_text(encoding="utf-8")) if SAVED.exists() else []
    jobs, failed = collect(companies, saved, today)
    if len(failed) == len(companies):
        sys.exit("Every company failed, so the list was left unchanged.")
    SAVED.write_text(json.dumps(jobs, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    README.write_text(build_readme(jobs, len(companies) - len(failed), today), encoding="utf-8")
    print(f"\n{len(jobs)} tech internships written to README.md")
    if failed:
        print(f"{len(failed)} career pages failed. Search this log for FAILED.")


if __name__ == "__main__":
    main()
