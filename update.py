"""Builds README.md: a daily list of open internships from company career pages.

Uses the public Greenhouse, Lever and Ashby job feeds. No API keys, no installs.
Run it with:  python update.py
"""
import json
import re
import sys
import urllib.parse
import urllib.request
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
    years = [int(year) for year in YEAR.findall(title)]
    return not years or max(years) >= TARGET_YEAR


def collect(companies, saved, today):
    first_seen = {job["url"]: job["posted"] for job in saved}
    jobs, failed = {}, []
    for company in companies:
        name = company["name"]
        try:
            slug = urllib.parse.quote(company["slug"], safe="")
            rows = list(read_feed(company["system"], fetch(FEEDS[company["system"]].format(slug))))
        except Exception as error:
            print(f"FAILED  {name}: {error}")
            failed.append(name)
            # Keep yesterday's jobs so one bad request doesn't empty the list.
            jobs.update({job["url"]: job for job in saved if job["company"] == name})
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
                }
        print(f"ok      {name}: {found} internships from {len(rows)} jobs")
    ordered = sorted(jobs.values(), key=lambda job: (job["company"].lower(), job["title"]))
    ordered.sort(key=lambda job: job["posted"], reverse=True)
    return ordered, failed


def cell(text):
    text = re.sub(r"\s+", " ", text)
    return text.replace("<", "&lt;").replace("|", "\\|").replace("[", "\\[").replace("]", "\\]")


def build_readme(jobs, company_count, today):
    lines = [
        f"# {TARGET_YEAR} Internships, Updated Daily",
        "",
        "Open internships pulled straight from company career pages. "
        "Every link goes to the employer's own posting.",
        "",
        f"**{len(jobs)} open internships** from {company_count} companies checked. Last updated {today}.",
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
    print(f"\n{len(jobs)} internships written to README.md")
    if failed:
        print("Check these in companies.json:", ", ".join(failed))


if __name__ == "__main__":
    main()
