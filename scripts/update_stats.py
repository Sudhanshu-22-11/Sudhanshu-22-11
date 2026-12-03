#!/usr/bin/env python3
"""Auto-update Sudhanshu's GitHub profile SVGs with live contributions, streak, repos, and language stats."""

from __future__ import annotations

import json
import os
import re
import urllib.request
from datetime import datetime, timezone

USERNAME = os.environ.get("GITHUB_REPOSITORY_OWNER", "Sudhanshu-22-11")
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def http_get(url: str, headers: dict[str, str] | None = None) -> str:
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "github-profile-updater"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8")


def fetch_via_graphql() -> dict | None:
    if not TOKEN:
        return None
    query = """
    query($login: String!) {
      user(login: $login) {
        followers { totalCount }
        repositories(ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC, first: 100) {
          totalCount
          nodes {
            stargazerCount
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
              edges { size node { name } }
            }
          }
        }
        contributionsCollection {
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays { date contributionCount }
            }
          }
        }
      }
    }
    """
    payload = json.dumps({"query": query, "variables": {"login": USERNAME}}).encode()
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"bearer {TOKEN}",
            "Content-Type": "application/json",
            "User-Agent": "github-profile-updater",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    user = data.get("data", {}).get("user")
    if not user:
        return None

    days = [
        (d["date"], d["contributionCount"])
        for w in user["contributionsCollection"]["contributionCalendar"]["weeks"]
        for d in w["contributionDays"]
    ]
    lang_totals: dict[str, int] = {}
    stars = 0
    for r in user["repositories"]["nodes"]:
        stars += r.get("stargazerCount", 0)
        for edge in r.get("languages", {}).get("edges", []):
            name = edge["node"]["name"]
            lang_totals[name] = lang_totals.get(name, 0) + edge["size"]

    return {
        "total_contribs": user["contributionsCollection"]["contributionCalendar"]["totalContributions"],
        "public_repos": user["repositories"]["totalCount"],
        "followers": user["followers"]["totalCount"],
        "stars": stars,
        "days": sorted(days),
        "lang_totals": lang_totals,
    }


def fetch_via_rest() -> dict:
    headers = {"User-Agent": "github-profile-updater"}
    if TOKEN:
        headers["Authorization"] = f"token {TOKEN}"

    user = json.loads(http_get(f"https://api.github.com/users/{USERNAME}", headers))
    repos = json.loads(http_get(f"https://api.github.com/users/{USERNAME}/repos?per_page=100", headers))

    lang_totals: dict[str, int] = {}
    stars = 0
    for r in repos:
        if r.get("fork"):
            continue
        stars += r.get("stargazers_count", 0)
        langs = json.loads(http_get(r["languages_url"], headers))
        for k, v in langs.items():
            lang_totals[k] = lang_totals.get(k, 0) + v

    html = http_get(f"https://github.com/users/{USERNAME}/contributions")
    id_to_date = {v: k for k, v in re.findall(r'data-date="(\d{4}-\d{2}-\d{2})"[^>]*id="([^"]+)"', html)}
    counts: dict[str, int] = {}
    for tid, cnt in re.findall(r'for="([^"]+)"[^>]*>(No|\d+)\s+contribution', html):
        if tid in id_to_date:
            counts[id_to_date[tid]] = 0 if cnt == "No" else int(cnt)
    days = sorted(counts.items())

    return {
        "total_contribs": sum(c for _, c in days),
        "public_repos": user.get("public_repos", 0),
        "followers": user.get("followers", 0),
        "stars": stars,
        "days": days,
        "lang_totals": lang_totals,
    }


def compute_streaks(days: list[tuple[str, int]]) -> tuple[int, int]:
    longest, cur = 0, 0
    for _, c in days:
        if c > 0:
            cur += 1
            longest = max(longest, cur)
        else:
            cur = 0
    idx = len(days) - 1
    if idx >= 0 and days[idx][1] == 0:
        idx -= 1
    curr_streak = 0
    while idx >= 0 and days[idx][1] > 0:
        curr_streak += 1
        idx -= 1
    return curr_streak, longest


def compute_grade(contribs: int, repos: int, stars: int) -> str:
    score = contribs + repos * 8 + stars * 12
    if score >= 300:
        return "S"
    if score >= 180:
        return "A+"
    if score >= 100:
        return "A"
    return "B+"


def set_text_by_id(svg: str, elem_id: str, new_text: str) -> str:
    pattern = rf'(<text[^>]*\bid="{re.escape(elem_id)}"[^>]*>)[^<]*(</text>)'
    return re.sub(pattern, rf"\g<1>{new_text}\g<2>", svg, count=1)


def set_attr_by_id(svg: str, elem_id: str, attr: str, new_val: str) -> str:
    pattern = rf'(<[^>]*\bid="{re.escape(elem_id)}"[^>]*\b{re.escape(attr)}=")[^"]*(")'
    return re.sub(pattern, rf"\g<1>{new_val}\g<2>", svg, count=1)


def update_file(path: str, transform) -> bool:
    old = open(path, "r", encoding="utf-8").read()
    new = transform(old)
    if new != old:
        open(path, "w", encoding="utf-8").write(new)
        return True
    return False


def main() -> None:
    stats = fetch_via_graphql() or fetch_via_rest()
    total_contribs = stats["total_contribs"]
    public_repos = stats["public_repos"]
    followers = stats["followers"]
    stars = stats["stars"]
    curr_streak, longest_streak = compute_streaks(stats["days"])
    grade = compute_grade(total_contribs, public_repos, stars)

    lang_sum = sum(stats["lang_totals"].values()) or 1
    top_langs = sorted(stats["lang_totals"].items(), key=lambda kv: -kv[1])[:4]
    stamp = datetime.now(timezone.utc).strftime("SYNCED %d %b %Y")

    changed = False

    def patch_stats(svg: str) -> str:
        svg = set_text_by_id(svg, "st-contribs", str(total_contribs))
        svg = set_text_by_id(svg, "st-repos", str(public_repos))
        svg = set_text_by_id(svg, "st-followers", str(followers))
        svg = set_text_by_id(svg, "st-stars", str(stars))
        svg = set_text_by_id(svg, "st-grade", grade)
        svg = set_text_by_id(svg, "st-streak-total", str(total_contribs))
        svg = set_text_by_id(svg, "st-streak-curr", str(curr_streak))
        svg = set_text_by_id(svg, "st-streak-longest", str(longest_streak))
        svg = set_text_by_id(svg, "st-updated", stamp)
        for i, (lname, lbytes) in enumerate(top_langs):
            pct = lbytes * 100.0 / lang_sum
            lw = max(8, int(310 * (pct / 100.0)))
            svg = set_text_by_id(svg, f"st-lang-{i}-name", lname)
            svg = set_text_by_id(svg, f"st-lang-{i}-pct", f"{pct:.1f}%")
            svg = set_attr_by_id(svg, f"st-lang-{i}-bar", "width", str(lw))
        return svg

    changed |= update_file(os.path.join(ROOT, "stats.svg"), patch_stats)
    changed |= update_file(
        os.path.join(ROOT, "hero.svg"),
        lambda s: set_text_by_id(set_text_by_id(s, "h-stat-contribs", f"{total_contribs}+"), "h-stat-repos", str(public_repos)),
    )
    changed |= update_file(
        os.path.join(ROOT, "hero-light.svg"),
        lambda s: set_text_by_id(set_text_by_id(s, "hl-stat-contribs", f"{total_contribs}+"), "hl-stat-repos", str(public_repos)),
    )
    changed |= update_file(
        os.path.join(ROOT, "id-dashboard.svg"),
        lambda s: set_text_by_id(set_text_by_id(s, "d-stat-contribs", str(total_contribs)), "d-stat-repos", str(public_repos)),
    )
    changed |= update_file(
        os.path.join(ROOT, "link-github.svg"),
        lambda s: set_text_by_id(s, "lk1-stat-sub", f"{public_repos} public repos • {total_contribs}+ yearly contributions"),
    )

    if changed:
        readme_path = os.path.join(ROOT, "README.md")
        readme = open(readme_path, "r", encoding="utf-8").read()
        m = re.search(r"\?v=(\d+)", readme)
        if m:
            next_v = int(m.group(1)) + 1
            readme_new = re.sub(r"\?v=\d+", f"?v={next_v}", readme)
            open(readme_path, "w", encoding="utf-8").write(readme_new)
            print(f"Updated stats & bumped README cache version to ?v={next_v}")
    else:
        print("Stats unchanged; no SVG edits required.")

    print(
        f"Summary -> contribs={total_contribs}, curr_streak={curr_streak}, "
        f"longest_streak={longest_streak}, repos={public_repos}, followers={followers}, stars={stars}, grade={grade}"
    )


if __name__ == "__main__":
    main()
