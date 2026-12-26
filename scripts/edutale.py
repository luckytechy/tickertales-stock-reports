#!/usr/bin/env python3
"""Write one Edutale (a short investor explainer) for tickertales.in/education.

    python scripts/edutale.py due     # prints "yes" or "no" (nothing in 5 days?)
    python scripts/edutale.py write   # writes docs/edutales/<slug>.json + latest.json

Writing is two separate Claude runs: one researches and drafts, a second one
that has not seen the first's reasoning checks every fact against live sources.
Anything it can't confirm is corrected or cut, and if the explainer isn't sound
nothing is published. Code then checks length, format and banned words.
"""
import csv, json, os, re, sys, urllib.request
from datetime import datetime, timedelta, timezone

SITE = "https://www.tickertales.in"
QUEUE = "queue/edutales.json"
OUT = "docs/edutales"
USAGE = "logs/edutales_usage.csv"
MIN_GAP_DAYS = 5
# One a week, about tax and SEBI rules, published without a person reading it:
# worth the more thorough model. StockSense reports use a cheaper one.
MODEL = os.environ.get("EDUTALE_MODEL") or "claude-sonnet-5-6"
MAX_USD = float(os.environ.get("MAX_EDUTALE_USD") or "2.00")

RULES = """You write Edutales for Ticker Tales, an Indian markets publication:
short, evergreen explainers for ordinary retail investors.

VOICE: plain English, short sentences, warm and direct. Explain every term the
first time. One everyday analogy at most. No hype, no filler, no exclamation
marks, no "in today's fast-paced world".

SHAPE: 450-750 words of Markdown, 3 to 5 sections, each starting with a "## "
heading. No H1, no images, no tables, no links, no source list. Start with what
the thing is, then the distinction people usually miss, then a section headed
"## A real example: ..." about a real Indian company or rule with real dates and
numbers, then what an ordinary investor can take from it. Bold a key term once.

HARD RULES
1. Never invent a number, date, name or rule. Verify each on the web, preferring
   SEBI, NSE, BSE, RBI, the Income Tax Department, the Companies Act and company
   filings. If you can't confirm it, leave it out.
2. Indian rules and tax rates change often. Use what is in force today and give
   the date it took effect.
3. Never advise: no buy, sell, hold, target price or "you should invest". Explain
   how things work and what to look at.
4. Never mention grey market premium or GMP.
5. Don't narrate the research ("sources say", "according to ..."). State facts.
   Naming the regulator that made a rule is fine.
6. Say nothing negative about a company or person beyond what a regulator, court
   or the company itself has put on record.
"""

DRAFT_FORMAT = """Return ONLY valid JSON, no markdown fences:
{"title": "a curious, specific question or statement, under 90 characters",
 "description": "1-2 sentences under 240 characters that make someone click",
 "meta_title": "under 65 characters",
 "meta_description": "under 160 characters",
 "body_markdown": "the explainer",
 "sources": ["https://... every page you relied on"]}"""

CHECK = RULES + """
You are now the fact-checker, not the writer. The draft goes live with no one
else reading it. Treat every number, date, name, rule and tax rate as unproven:
look each one up yourself. Fix what is wrong or out of date, cut what you cannot
confirm, and keep the voice and shape. If the central explanation is wrong or too
little survives, reject it.

Return ONLY valid JSON, no markdown fences:
{"verdict": "publish" or "reject", "reason": "one sentence",
 "changes": ["each correction or cut you made"],
 "title": "...", "description": "...", "meta_title": "...",
 "meta_description": "...", "body_markdown": "the full corrected explainer",
 "sources": ["https://... pages that confirm the facts"]}"""

BANNED = re.compile(r"\bgmp\b|gr[ea]y[- ]market|\btarget price\b|\byou should (buy|sell|hold|invest)\b"
                    r"|\b(strong|must) buy\b|\baccording to\b", re.I)


def live_explainers(xml=None):
    """{slug: last changed} for every explainer on the site, from its sitemap."""
    if xml is None:
        req = urllib.request.Request(SITE + "/sitemap.xml", headers={"User-Agent": "Mozilla/5.0"})
        xml = urllib.request.urlopen(req, timeout=30).read().decode()
    found = {}
    for block in re.findall(r"<url>(.*?)</url>", xml, re.S):
        slug = re.search(r"/education/([a-z0-9-]+)</loc>", block)
        when = re.search(r"<lastmod>([^<]+)</lastmod>", block)
        if slug:
            found[slug[1]] = datetime.fromisoformat(when[1].replace("Z", "+00:00")) if when else None
    if not found:
        raise RuntimeError("no explainers found in the sitemap - not guessing")
    return found


def is_due(live, now):
    newest = max((d for d in live.values() if d), default=None)
    return newest is None or now - newest >= timedelta(days=MIN_GAP_DAYS)


def next_topic(topics, live):
    return next((t for t in topics if t["slug"] not in live), None)


def problems(e):
    """Reasons this explainer must not be published (empty list = fine)."""
    out = []
    for k, cap in (("title", 160), ("description", 300), ("meta_title", 70), ("meta_description", 180)):
        v = e.get(k)
        if not isinstance(v, str) or not v.strip():
            out.append(f"{k} is missing")
        elif len(v) > cap:
            out.append(f"{k} is {len(v)} characters (limit {cap})")
    body = e.get("body_markdown") or ""
    words = len(body.split())
    if not 350 <= words <= 950:
        out.append(f"body is {words} words (350-950)")
    if len(re.findall(r"^## \S", body, re.M)) < 3:
        out.append("fewer than 3 sections")
    if re.search(r"^# |<[a-z]+|\]\(|https?://", body, re.M):
        out.append("body has a top heading, HTML or a link")
    hit = BANNED.search(" ".join(str(e.get(k) or "") for k in
                                 ("title", "description", "meta_title", "meta_description", "body_markdown")))
    if hit:
        out.append(f"banned wording: {hit[0]}")
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", e.get("slug") or ""):
        out.append("bad slug")
    if len(e.get("sources") or []) < 2:
        out.append("fewer than 2 sources")
    return out


def ask(step, prompt, system):
    import write_analysis as wa
    token = (os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or os.environ.get("ANTHROPIC_API_KEY") or "").strip()
    if not token.startswith("sk-ant-oat"):
        raise RuntimeError("no Claude Code token is set")
    os.makedirs("build", exist_ok=True)
    wa.USAGE_PATH = "build/edutale_usage.json"
    try:
        text = wa.via_claude_code(token, prompt, system=system, model=MODEL, max_usd=MAX_USD)
    finally:
        if os.path.exists(wa.USAGE_PATH):
            u = json.load(open(wa.USAGE_PATH))
            os.remove(wa.USAGE_PATH)
            new = not os.path.exists(USAGE)
            os.makedirs("logs", exist_ok=True)
            with open(USAGE, "a", newline="") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["date", "step", "model", "turns", "total_tokens", "api_equiv_usd"])
                w.writerow([datetime.now(timezone.utc).date(), step, (u.get("model") or "").replace(",", "+"),
                            u.get("turns"), u.get("total_tokens"), u.get("api_equivalent_usd")])
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise RuntimeError(f"{step}: no JSON in the reply")
    try:
        return json.loads(m[0], strict=False)
    except json.JSONDecodeError:
        from json_repair import repair_json
        fixed = repair_json(m[0], return_objects=True)
        if not isinstance(fixed, dict):
            raise RuntimeError(f"{step}: unreadable JSON")
        return fixed


def write():
    now = datetime.now(timezone.utc)
    live = live_explainers()
    topic = next_topic(json.load(open(QUEUE))["topics"], live)
    today = f"Today is {now:%d %B %Y}."
    existing = "Already published (don't repeat these):\n" + "\n".join(sorted(live))
    if topic:
        job = f"Write the Edutale on this topic: {topic['topic']}."
        fmt = DRAFT_FORMAT
    else:
        job = "Pick a topic Indian retail investors often get wrong that isn't covered yet, and write the Edutale."
        fmt = DRAFT_FORMAT.replace('{"title"', '{"slug": "short-lowercase-words-with-hyphens",\n "title"')
    draft = ask("write", f"{today} {job}\n\n{existing}", RULES + "\n" + fmt)
    slug = topic["slug"] if topic else str(draft.get("slug") or "")
    if slug in live:
        raise RuntimeError(f"{slug} is already on the site")

    checked = ask("check", f"{today} Fact-check this draft.\n\n{json.dumps(draft, ensure_ascii=False, indent=1)}", CHECK)
    print("Fact-check:", checked.get("verdict"), "-", checked.get("reason"))
    for c in checked.get("changes") or []:
        print("  *", c)
    if checked.get("verdict") != "publish":
        raise RuntimeError("the fact-checker rejected this explainer")

    item = {k: checked.get(k) for k in ("title", "description", "meta_title", "meta_description",
                                        "body_markdown", "sources")}
    item["slug"] = slug
    bad = problems(item)
    if bad:
        raise RuntimeError("not publishable: " + "; ".join(bad))

    item["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    item["check_notes"] = checked.get("changes") or []
    os.makedirs(OUT, exist_ok=True)
    for name in (slug, "latest"):
        json.dump(item, open(f"{OUT}/{name}.json", "w"), indent=2, ensure_ascii=False)
    print(f"Wrote {slug}: {item['title']}")


if __name__ == "__main__":
    if sys.argv[1:] == ["due"]:
        print("yes" if is_due(live_explainers(), datetime.now(timezone.utc)) else "no")
    elif sys.argv[1:] == ["write"]:
        try:
            write()
        except Exception as e:
            print(f"::error::Edutale: {e}. Nothing was published.")
            sys.exit(1)
    else:
        sys.exit(__doc__)
