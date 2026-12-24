#!/usr/bin/env python3
"""
Generate live, auto-updating cyber-quantum GitHub telemetry SVGs for pradyotqc.

Outputs:
  - assets/activity_telemetry.svg   (Live Flux Spectrum, Dials, 12-Wk Lattice, Ticker)
  - assets/contribution_graph.svg   (1-Year Area Spline + 52-Wk Heatmap + Peaks)
  - assets/streak_metrics.svg       (Current Streak, Total, Longest Streak, Repo Matrix)

Zero third-party badge server downtime: runs locally or via GitHub Actions
using the GitHub REST/GraphQL API with automatic fallback to jogruber's
public contributions endpoint.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import math
import os
import pathlib
import urllib.error
import urllib.request
from collections import Counter
from typing import Any

USERNAME = os.environ.get("GITHUB_USERNAME", "pradyotqc")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "assets"

MONO_FONT = (
    "ui-monospace, 'SF Mono', 'Cascadia Code', 'JetBrains Mono', "
    "'Fira Code', 'Consolas', 'Liberation Mono', monospace"
)

LANG_COLORS = {
    "Python": "#22d3ee",
    "Jupyter Notebook": "#818cf8",
    "OpenQASM": "#f472b6",
    "C++": "#38bdf8",
    "C": "#60a5fa",
    "CUDA": "#34d399",
    "Shell": "#fbbf24",
    "TeX": "#a78bfa",
    "HTML": "#fb7185",
    "JavaScript": "#fde047",
}


def http_get_json(url: str, headers: dict[str, str] | None = None) -> Any:
    req_headers = {"User-Agent": f"{USERNAME}-telemetry/2.0", "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def gh_headers() -> dict[str, str]:
    h = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        h["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return h


def fetch_contributions_graphql() -> dict[str, Any] | None:
    if not GITHUB_TOKEN:
        return None
    query = """
    query($login: String!) {
      user(login: $login) {
        createdAt
        followers { totalCount }
        repositories(first: 100, privacy: PUBLIC, ownerAffiliations: OWNER) {
          totalCount
          nodes {
            name
            stargazerCount
            forkCount
            isFork
            pushedAt
            primaryLanguage { name }
          }
        }
        contributionsCollection {
          contributionYears
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
                contributionLevel
              }
            }
          }
        }
      }
    }
    """
    payload = json.dumps({"query": query, "variables": {"login": USERNAME}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {GITHUB_TOKEN}",
            "Content-Type": "application/json",
            "User-Agent": f"{USERNAME}-telemetry/2.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if "errors" in data or not data.get("data", {}).get("user"):
            return None
        user = data["data"]["user"]
        years = user["contributionsCollection"]["contributionYears"]
        # Fetch all-time total across years in a single extra query
        year_total = 0
        if years:
            aliases = "\n".join(
                f'y{y}: contributionsCollection(from: "{y}-01-01T00:00:00Z", to: "{y}-12-31T23:59:59Z") '
                f"{{ contributionCalendar {{ totalContributions }} }}"
                for y in years
            )
            yq = f'query($login: String!) {{ user(login: $login) {{ {aliases} }} }}'
            yreq = urllib.request.Request(
                "https://api.github.com/graphql",
                data=json.dumps({"query": yq, "variables": {"login": USERNAME}}).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {GITHUB_TOKEN}",
                    "Content-Type": "application/json",
                    "User-Agent": f"{USERNAME}-telemetry/2.0",
                },
                method="POST",
            )
            with urllib.request.urlopen(yreq, timeout=20) as resp:
                ydata = json.loads(resp.read().decode("utf-8"))
            if "data" in ydata and ydata["data"].get("user"):
                for y in years:
                    year_total += ydata["data"]["user"][f"y{y}"]["contributionCalendar"]["totalContributions"]

        level_map = {
            "NONE": 0,
            "FIRST_QUARTILE": 1,
            "SECOND_QUARTILE": 2,
            "THIRD_QUARTILE": 3,
            "FOURTH_QUARTILE": 4,
        }
        days = []
        for week in user["contributionsCollection"]["contributionCalendar"]["weeks"]:
            for d in week["contributionDays"]:
                days.append({
                    "date": d["date"],
                    "count": d["contributionCount"],
                    "level": level_map.get(d["contributionLevel"], 0),
                })
        days.sort(key=lambda x: x["date"])
        repos = user["repositories"]["nodes"]
        last_year = user["contributionsCollection"]["contributionCalendar"]["totalContributions"]
        return {
            "days": days,
            "total_all": year_total or last_year,
            "total_year": last_year,
            "public_repos": user["repositories"]["totalCount"],
            "followers": user["followers"]["totalCount"],
            "repos": repos,
            "created_at": user["createdAt"][:10],
        }
    except Exception:
        return None


def fetch_telemetry() -> dict[str, Any]:
    gql = fetch_contributions_graphql()
    days: list[dict[str, Any]] = []
    total_all = 0
    total_year = 0
    public_repos = 0
    followers = 0
    stars = 0
    lang_counter: Counter[str] = Counter()
    recent_repos: list[dict[str, str]] = []
    created_at = "2024-04-05"
    first_contrib = "2024-04-04"

    if gql:
        days = gql["days"]
        total_all = gql["total_all"]
        total_year = gql["total_year"]
        public_repos = gql["public_repos"]
        followers = gql["followers"]
        created_at = gql["created_at"]
        for r in gql["repos"]:
            stars += r.get("stargazerCount", 0)
            lang = (r.get("primaryLanguage") or {}).get("name")
            if lang:
                lang_counter[lang] += 1
        sorted_repos = sorted(
            gql["repos"], key=lambda r: r.get("pushedAt") or "", reverse=True
        )
        for r in sorted_repos[:8]:
            lang = (r.get("primaryLanguage") or {}).get("name") or "CODE"
            pushed = (r.get("pushedAt") or "")[:10]
            recent_repos.append({"name": r["name"], "lang": lang, "date": pushed})
    else:
        # Public API fallback (works with zero secrets!)
        c_all = http_get_json(f"https://github-contributions-api.jogruber.de/v4/{USERNAME}?y=all")
        all_days = sorted(c_all.get("contributions", []), key=lambda x: x["date"])
        total_all = sum(int(v) for v in c_all.get("total", {}).values())
        c_last = http_get_json(f"https://github-contributions-api.jogruber.de/v4/{USERNAME}?y=last")
        days = sorted(c_last.get("contributions", []), key=lambda x: x["date"])
        total_year = sum(d["count"] for d in days)
        nonzero_all = [d["date"] for d in all_days if d["count"] > 0]
        if nonzero_all:
            first_contrib = nonzero_all[0]

        user = http_get_json(f"https://api.github.com/users/{USERNAME}", gh_headers())
        public_repos = int(user.get("public_repos", 0))
        followers = int(user.get("followers", 0))
        created_at = (user.get("created_at") or created_at)[:10]

        repos = http_get_json(
            f"https://api.github.com/users/{USERNAME}/repos?per_page=100&sort=pushed",
            gh_headers(),
        )
        for r in repos:
            stars += int(r.get("stargazers_count", 0))
            lang = r.get("language")
            if lang:
                lang_counter[lang] += 1
        for r in repos[:8]:
            recent_repos.append({
                "name": r["name"],
                "lang": r.get("language") or "CODE",
                "date": (r.get("pushed_at") or "")[:10],
            })

    # Try enriching all-time streaks via jogruber y=all (for accurate longest streak)
    all_days_for_streak = days
    if gql:
        try:
            c_all = http_get_json(f"https://github-contributions-api.jogruber.de/v4/{USERNAME}?y=all")
            fetched_all = sorted(c_all.get("contributions", []), key=lambda x: x["date"])
            if fetched_all:
                all_days_for_streak = fetched_all
                nonzero_all = [d["date"] for d in fetched_all if d["count"] > 0]
                if nonzero_all:
                    first_contrib = nonzero_all[0]
        except Exception:
            pass
    else:
        try:
            c_all = http_get_json(f"https://github-contributions-api.jogruber.de/v4/{USERNAME}?y=all")
            all_days_for_streak = sorted(c_all.get("contributions", []), key=lambda x: x["date"])
        except Exception:
            pass

    # Compute exact streaks
    today_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    valid_days = [d for d in all_days_for_streak if d["date"] <= today_iso]
    if not valid_days:
        valid_days = all_days_for_streak

    longest_len = 0
    longest_start = ""
    longest_end = ""
    run_len = 0
    run_start = ""
    prev_date: dt.date | None = None

    for d in valid_days:
        cur_date = dt.date.fromisoformat(d["date"])
        if d["count"] > 0:
            if prev_date and (cur_date - prev_date).days == 1 and run_len > 0:
                run_len += 1
            else:
                run_len = 1
                run_start = d["date"]
            if run_len >= longest_len:
                longest_len = run_len
                longest_start = run_start
                longest_end = d["date"]
        else:
            run_len = 0
            run_start = ""
        prev_date = cur_date

    # Current streak: allow today to have 0 commits if yesterday had commits
    curr_len = 0
    curr_start = ""
    curr_end = ""
    if valid_days:
        idx = len(valid_days) - 1
        if valid_days[idx]["date"] == today_iso and valid_days[idx]["count"] == 0:
            idx -= 1
        if idx >= 0 and valid_days[idx]["count"] > 0:
            curr_end = valid_days[idx]["date"]
            j = idx
            expected = dt.date.fromisoformat(curr_end)
            while j >= 0 and valid_days[j]["count"] > 0:
                jd = dt.date.fromisoformat(valid_days[j]["date"])
                if jd != expected:
                    break
                curr_start = valid_days[j]["date"]
                curr_len += 1
                expected = jd - dt.timedelta(days=1)
                j -= 1

    # Also verify exact streak-stats JSON if reachable (keeps 100% parity with GitHub)
    try:
        ss = http_get_json(f"https://streak-stats.demolab.com/?user={USERNAME}&type=json")
        if isinstance(ss, dict) and ss.get("totalContributions", 0) > 0:
            total_all = max(total_all, int(ss["totalContributions"]))
            if ss.get("firstContribution"):
                first_contrib = ss["firstContribution"]
            ls = ss.get("longestStreak", {})
            if ls.get("length", 0) >= longest_len:
                longest_len = int(ls["length"])
                longest_start = ls.get("start", longest_start)
                longest_end = ls.get("end", longest_end)
            cs = ss.get("currentStreak", {})
            if cs.get("length") is not None:
                curr_len = int(cs["length"])
                curr_start = cs.get("start", curr_start)
                curr_end = cs.get("end", curr_end)
    except Exception:
        pass

    # Last-year metrics
    days_clean = [d for d in days if d["date"] <= today_iso]
    if not days_clean:
        days_clean = days
    active_days_year = sum(1 for d in days_clean if d["count"] > 0)
    last_30 = days_clean[-30:] if len(days_clean) >= 30 else days_clean
    last_30_commits = sum(d["count"] for d in last_30)
    last_30_active = sum(1 for d in last_30 if d["count"] > 0)
    best_day = max(days_clean, key=lambda d: d["count"]) if days_clean else {"date": today_iso, "count": 0}

    # Weekly buckets across the last 52 weeks
    weekly: list[dict[str, Any]] = []
    # Align chunks of 7 ending at the latest day
    chunk_days = days_clean[-364:] if len(days_clean) >= 364 else days_clean
    pad = (7 - (len(chunk_days) % 7)) % 7
    padded = ([{"date": "", "count": 0, "level": 0}] * pad) + chunk_days
    for i in range(0, len(padded), 7):
        w = padded[i : i + 7]
        valid_w = [x for x in w if x["date"]]
        if not valid_w:
            continue
        weekly.append({
            "start": valid_w[0]["date"],
            "end": valid_w[-1]["date"],
            "count": sum(x["count"] for x in valid_w),
            "days": w,
        })

    # Recent public events for ticker
    feed_items: list[str] = []
    try:
        events = http_get_json(
            f"https://api.github.com/users/{USERNAME}/events/public?per_page=15",
            gh_headers(),
        )
        seen = set()
        for e in events:
            repo = e.get("repo", {}).get("name", "").split("/")[-1].upper()
            etype = e.get("type", "Event").replace("Event", "").upper()
            date = (e.get("created_at") or "")[:10]
            token = f"{etype}:{repo}@{date}"
            if repo and token not in seen:
                seen.add(token)
                feed_items.append(f"[{date} · {etype} → {repo}]")
            if len(feed_items) >= 6:
                break
    except Exception:
        pass

    if len(feed_items) < 4:
        for r in recent_repos[:5]:
            item = f"[{r['date']} · SYNC → {r['name'].upper()} ({r['lang'].upper()})]"
            if item not in feed_items:
                feed_items.append(item)

    top_langs = lang_counter.most_common(5)
    total_lang_repos = sum(c for _, c in top_langs) or 1

    return {
        "updated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "days": days_clean,
        "weekly": weekly,
        "total_all": total_all,
        "total_year": total_year,
        "first_contrib": first_contrib,
        "created_at": created_at,
        "public_repos": public_repos,
        "followers": followers,
        "stars": stars,
        "curr_streak": {"length": curr_len, "start": curr_start, "end": curr_end},
        "longest_streak": {"length": longest_len, "start": longest_start, "end": longest_end},
        "active_days_year": active_days_year,
        "last_30_commits": last_30_commits,
        "last_30_active": last_30_active,
        "best_day": best_day,
        "top_langs": [(name, count, count / total_lang_repos) for name, count in top_langs],
        "feed_items": feed_items,
    }


def fmt_short_date(iso: str) -> str:
    if not iso:
        return "—"
    try:
        d = dt.date.fromisoformat(iso)
        return d.strftime("%b %-d, %Y")
    except Exception:
        return iso


def fmt_axis_month(iso: str) -> str:
    if not iso:
        return ""
    try:
        d = dt.date.fromisoformat(iso)
        return d.strftime("%b '%y").upper()
    except Exception:
        return ""


def catmull_rom_path(points: list[tuple[float, float]], clamp_y: float) -> str:
    if not points:
        return ""
    if len(points) == 1:
        return f"M {points[0][0]:.1f} {points[0][1]:.1f}"
    d = [f"M {points[0][0]:.1f} {points[0][1]:.1f}"]
    for i in range(len(points) - 1):
        p0 = points[max(i - 1, 0)]
        p1 = points[i]
        p2 = points[i + 1]
        p3 = points[min(i + 2, len(points) - 1)]
        c1x = p1[0] + (p2[0] - p0[0]) / 6.0
        c1y = min(clamp_y, max(12.0, p1[1] + (p2[1] - p0[1]) / 6.0))
        c2x = p2[0] - (p3[0] - p1[0]) / 6.0
        c2y = min(clamp_y, max(12.0, p2[1] - (p3[1] - p1[1]) / 6.0))
        d.append(f"C {c1x:.1f} {c1y:.1f}, {c2x:.1f} {c2y:.1f}, {p2[0]:.1f} {p2[1]:.1f}")
    return " ".join(d)


def heat_color(level: int) -> tuple[str, str]:
    # Returns (fill, opacity)
    palette = {
        0: ("#111a2c", "0.9"),
        1: ("#0e4a5f", "0.95"),
        2: ("#0284c7", "0.95"),
        3: ("#22d3ee", "0.95"),
        4: ("#818cf8", "1.0"),
    }
    return palette.get(level, ("#111a2c", "0.9"))


def render_activity_telemetry(data: dict[str, Any]) -> str:
    # Last 16 weeks of real weekly activity
    weeks_16 = data["weekly"][-16:]
    while len(weeks_16) < 16:
        weeks_16.insert(0, {"start": "", "end": "", "count": 0, "days": []})
    max_w = max((w["count"] for w in weeks_16), default=1) or 1
    peak_w = max(weeks_16, key=lambda w: w["count"])
    total_16w = sum(w["count"] for w in weeks_16)

    bars_svg = []
    bar_max_h = 104.0
    baseline_y = 114.0
    for i, w in enumerate(weeks_16):
        x = i * 20
        val = w["count"]
        ratio = val / max_w if max_w else 0
        h = max(8.0, ratio * bar_max_h) if val > 0 else 4.0
        y = baseline_y - h
        grad = "bar-grad-cyan" if i < 10 else "bar-grad-purple"
        if w is peak_w and val > 0:
            grad = "bar-grad-peak"
        delay = f"{(i * 0.14):.2f}s"
        # GPU-safe scaleY animation anchored at bar bottom (no SVG height/y CSS animation!)
        op = "1" if val > 0 else "0.35"
        bars_svg.append(
            f'<rect x="{x}" y="{y:.1f}" width="13" height="{h:.1f}" rx="3" '
            f'fill="url(#{grad})" opacity="{op}" class="b-pulse" '
            f'style="animation-delay: {delay};" />'
        )
        if w is peak_w and val > 0:
            bars_svg.append(
                f'<text x="{x + 6.5:.1f}" y="{max(y - 5, 10):.1f}" fill="#f8fafc" '
                f'font-size="7.5" font-weight="700" text-anchor="middle" class="t-mono">{val}</text>'
            )

    axis_labels = [
        (0, weeks_16[0]["start"]),
        (5, weeks_16[5]["start"]),
        (10, weeks_16[10]["start"]),
        (15, "NOW"),
    ]
    axis_svg = []
    for idx, label in axis_labels:
        txt = label if label == "NOW" else (dt.date.fromisoformat(label).strftime("%b %d").upper() if label else "")
        color = "#22d3ee" if label == "NOW" else "#64748b"
        weight = "700" if label == "NOW" else "500"
        anchor = "end" if idx == 15 else "start"
        x_pos = 342 if idx == 15 else 26 + idx * 20
        axis_svg.append(
            f'<text x="{x_pos}" y="182" fill="{color}" font-size="8" font-weight="{weight}" '
            f'text-anchor="{anchor}" class="t-mono">{html.escape(txt)}</text>'
        )

    # Dial metrics (100% REAL!)
    circ = 2 * math.pi * 35  # 219.91
    days_30_pct = min(100.0, (data["last_30_active"] / 30.0) * 100.0)
    dial1_offset = circ * (1.0 - max(0.06, days_30_pct / 100.0))

    curr_len = data["curr_streak"]["length"]
    long_len = max(1, data["longest_streak"]["length"])
    streak_pct = min(100.0, (curr_len / long_len) * 100.0)
    dial2_offset = circ * (1.0 - max(0.08, streak_pct / 100.0))

    # 12-week Quantum Coupling Lattice Heatmap (last 84 days -> 12 cols x 7 rows)
    last_84 = data["days"][-84:]
    pad_l = max(0, 84 - len(last_84))
    grid_84 = ([{"date": "", "count": 0, "level": 0}] * pad_l) + last_84
    lattice_svg = []
    # Coupling wires
    for r in range(7):
        y = 14 + r * 17
        lattice_svg.append(
            f'<line x1="12" y1="{y}" x2="168" y2="{y}" stroke="#162238" stroke-width="0.9" />'
        )
    for c in range(12):
        x = 12 + c * 14.2
        lattice_svg.append(
            f'<line x1="{x:.1f}" y1="14" x2="{x:.1f}" y2="116" stroke="#162238" stroke-width="0.9" />'
        )
    for idx, day in enumerate(grid_84[:84]):
        col = idx // 7
        row = idx % 7
        cx = 12 + col * 14.2
        cy = 14 + row * 17
        lvl = day.get("level", 0)
        fill, op = heat_color(lvl)
        rad = 3.2 if lvl == 0 else (4.0 if lvl <= 2 else 4.7)
        cls = " lat-pulse" if lvl >= 3 else ""
        glow = ' filter="url(#act-glow-cyan)"' if lvl == 4 else ""
        delay = f' style="animation-delay: {(idx % 7) * 0.28:.2f}s;"' if lvl >= 3 else ""
        lattice_svg.append(
            f'<circle cx="{cx:.1f}" cy="{cy}" r="{rad}" fill="{fill}" opacity="{op}"{glow}{delay} class="lat-node{cls}" />'
        )

    # Seamless looping ticker text (duplicated twice with identical pixel stride)
    feed_str = "   •   ".join(data["feed_items"]) + "   •   "
    feed_escaped = html.escape(feed_str)
    # Estimate width conservatively (~6px per char at font-size 9.5 monospace)
    est_width = max(720, int(len(feed_str) * 5.85))
    ticker_dur = max(18, int(est_width / 42))

    peak_label = f"{peak_w['count']} / WK" if peak_w["count"] else "0 / WK"

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 356" width="100%" height="100%" role="img" aria-label="Live Telemetry and Real-Time Activity Metrics for {USERNAME}">
  <defs>
    <pattern id="telemetry-grid" width="22" height="22" patternUnits="userSpaceOnUse">
      <path d="M 22 0 L 0 0 0 22" fill="none" stroke="#131c2e" stroke-width="0.75" opacity="0.55" />
      <circle cx="22" cy="0" r="1.0" fill="#22d3ee" opacity="0.22" />
    </pattern>

    <linearGradient id="bar-grad-cyan" x1="0%" y1="100%" x2="0%" y2="0%">
      <stop offset="0%" stop-color="#0891b2" stop-opacity="0.35" />
      <stop offset="65%" stop-color="#22d3ee" stop-opacity="0.88" />
      <stop offset="100%" stop-color="#67e8f9" stop-opacity="1" />
    </linearGradient>

    <linearGradient id="bar-grad-purple" x1="0%" y1="100%" x2="0%" y2="0%">
      <stop offset="0%" stop-color="#4f46e5" stop-opacity="0.35" />
      <stop offset="65%" stop-color="#818cf8" stop-opacity="0.88" />
      <stop offset="100%" stop-color="#c4b5fd" stop-opacity="1" />
    </linearGradient>

    <linearGradient id="bar-grad-peak" x1="0%" y1="100%" x2="0%" y2="0%">
      <stop offset="0%" stop-color="#0284c7" stop-opacity="0.6" />
      <stop offset="55%" stop-color="#22d3ee" stop-opacity="0.95" />
      <stop offset="100%" stop-color="#f472b6" stop-opacity="1" />
    </linearGradient>

    <linearGradient id="act-border-grad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#22d3ee" stop-opacity="0.5" />
      <stop offset="50%" stop-color="#1e293b" stop-opacity="0.9" />
      <stop offset="100%" stop-color="#818cf8" stop-opacity="0.5" />
    </linearGradient>

    <filter id="act-glow-cyan" x="-40%" y="-40%" width="180%" height="180%">
      <feGaussianBlur stdDeviation="2.6" result="blur" />
      <feMerge>
        <feMergeNode in="blur" />
        <feMergeNode in="SourceGraphic" />
      </feMerge>
    </filter>

    <filter id="act-glow-purple" x="-40%" y="-40%" width="180%" height="180%">
      <feGaussianBlur stdDeviation="2.6" result="blur" />
      <feMerge>
        <feMergeNode in="blur" />
        <feMergeNode in="SourceGraphic" />
      </feMerge>
    </filter>

    <clipPath id="ticker-window-clip">
      <rect x="134" y="0" width="710" height="40" />
    </clipPath>

    <style>
      .t-mono {{ font-family: {MONO_FONT}; }}

      @keyframes barPulse {{
        0%, 100% {{ opacity: 0.86; filter: brightness(1); }}
        50% {{ opacity: 1; filter: brightness(1.22); }}
      }}
      .b-pulse {{
        transform-box: fill-box;
        transform-origin: center bottom;
        animation: barPulse 2.8s ease-in-out infinite;
      }}

      @keyframes ledPing {{
        0%, 100% {{ opacity: 1; }}
        50% {{ opacity: 0.25; }}
      }}
      .dial-led-ping {{ animation: ledPing 1.4s ease-in-out infinite; }}

      @keyframes latPulse {{
        0%, 100% {{ opacity: 0.82; }}
        50% {{ opacity: 1; }}
      }}
      .lat-pulse {{ animation: latPulse 2.4s ease-in-out infinite; }}

      @keyframes actTitleGlow {{
        0%, 100% {{ opacity: 0.92; }}
        50% {{ opacity: 1; }}
      }}
      .act-title-anim {{ animation: actTitleGlow 3s ease-in-out infinite; }}

      @keyframes tickerLoop {{
        0% {{ transform: translateX(0px); }}
        100% {{ transform: translateX(-{est_width}px); }}
      }}
      .ticker-move {{ animation: tickerLoop {ticker_dur}s linear infinite; }}
    </style>
  </defs>

  <!-- Container -->
  <rect x="10" y="10" width="900" height="336" rx="14" fill="#060911" stroke="url(#act-border-grad)" stroke-width="1.6" />
  <rect x="12" y="12" width="896" height="332" rx="12" fill="url(#telemetry-grid)" />

  <!-- Corner Brackets -->
  <path d="M 16 32 L 16 16 L 32 16" fill="none" stroke="#22d3ee" stroke-width="2.2" />
  <path d="M 904 32 L 904 16 L 888 16" fill="none" stroke="#22d3ee" stroke-width="2.2" />
  <path d="M 16 324 L 16 340 L 32 340" fill="none" stroke="#22d3ee" stroke-width="2.2" />
  <path d="M 904 324 L 904 340 L 888 340" fill="none" stroke="#22d3ee" stroke-width="2.2" />

  <!-- Header -->
  <g transform="translate(34, 34)">
    <circle cx="6" cy="7" r="4.5" fill="#22d3ee" class="dial-led-ping" filter="url(#act-glow-cyan)" />
    <text x="20" y="11" fill="#22d3ee" font-size="11.5" font-weight="700" letter-spacing="1.4" class="t-mono act-title-anim">
      06 // LIVE GITHUB TELEMETRY &amp; QUANTUM ACTIVITY DECK
    </text>
    <text x="852" y="11" fill="#64748b" font-size="9.2" font-weight="600" letter-spacing="0.8" class="t-mono" text-anchor="end">
      SYNCED: {html.escape(data["updated_utc"])} • AUTO-REFRESH: 6H
    </text>
  </g>

  <!-- PANEL 1: 16-WEEK REAL COMMIT FLUX SPECTRUM -->
  <g transform="translate(32, 62)">
    <rect x="0" y="0" width="368" height="210" rx="10" fill="#0b1120" stroke="#1e293b" stroke-width="1.2" />
    <text x="18" y="24" fill="#e2e8f0" font-size="10.5" font-weight="700" letter-spacing="1" class="t-mono">16-WK COMMIT SPECTRUM</text>
    <text x="350" y="24" fill="#22d3ee" font-size="9" font-weight="700" text-anchor="end" class="t-mono">{total_16w} COMMITS</text>

    <line x1="22" y1="163" x2="346" y2="163" stroke="#1e293b" stroke-width="1.2" />
    <line x1="22" y1="111" x2="346" y2="111" stroke="#142033" stroke-width="0.8" stroke-dasharray="3 3" />
    <line x1="22" y1="59" x2="346" y2="59" stroke="#142033" stroke-width="0.8" stroke-dasharray="3 3" />

    <g transform="translate(26, 49)">
      {"".join(bars_svg)}
    </g>

    {"".join(axis_svg)}
    <text x="18" y="199" fill="#38bdf8" font-size="8.7" font-weight="600" class="t-mono">
      PEAK WEEK: {peak_label} • LAST 30D: {data["last_30_commits"]} COMMITS
    </text>
  </g>

  <!-- PANEL 2: REAL TELEMETRY DIALS -->
  <g transform="translate(414, 62)">
    <rect x="0" y="0" width="248" height="210" rx="10" fill="#0b1120" stroke="#1e293b" stroke-width="1.2" />
    <text x="16" y="24" fill="#e2e8f0" font-size="10.5" font-weight="700" letter-spacing="1" class="t-mono">ACTIVITY BENCHMARKS</text>

    <!-- DIAL 1: 30-DAY ACTIVE RATIO -->
    <g transform="translate(22, 46)">
      <circle cx="45" cy="45" r="35" fill="none" stroke="#162032" stroke-width="6" />
      <circle cx="45" cy="45" r="35" fill="none" stroke="#22d3ee" stroke-width="6"
              stroke-dasharray="{circ:.2f}" stroke-dashoffset="{dial1_offset:.2f}"
              stroke-linecap="round" transform="rotate(-90 45 45)" filter="url(#act-glow-cyan)" />
      <g>
        <animateTransform attributeName="transform" type="rotate" from="0 45 45" to="360 45 45" dur="7s" repeatCount="indefinite" />
        <circle cx="45" cy="10" r="2.4" fill="#ffffff" />
      </g>
      <text x="45" y="43" fill="#ffffff" font-size="13.5" font-weight="800" text-anchor="middle" class="t-mono">{days_30_pct:.0f}%</text>
      <text x="45" y="56" fill="#22d3ee" font-size="7.2" font-weight="700" text-anchor="middle" class="t-mono">30D CADENCE</text>
      <text x="45" y="102" fill="#cbd5e1" font-size="8.7" font-weight="600" text-anchor="middle" class="t-mono">ACTIVE DAYS</text>
      <text x="45" y="115" fill="#64748b" font-size="8" text-anchor="middle" class="t-mono">{data["last_30_active"]} / 30 DAYS</text>
    </g>

    <!-- DIAL 2: STREAK VS RECORD -->
    <g transform="translate(136, 46)">
      <circle cx="45" cy="45" r="35" fill="none" stroke="#162032" stroke-width="6" />
      <circle cx="45" cy="45" r="35" fill="none" stroke="#818cf8" stroke-width="6"
              stroke-dasharray="{circ:.2f}" stroke-dashoffset="{dial2_offset:.2f}"
              stroke-linecap="round" transform="rotate(-90 45 45)" filter="url(#act-glow-purple)" />
      <g>
        <animateTransform attributeName="transform" type="rotate" from="360 45 45" to="0 45 45" dur="9s" repeatCount="indefinite" />
        <circle cx="45" cy="10" r="2.4" fill="#ffffff" />
      </g>
      <text x="45" y="43" fill="#ffffff" font-size="13.5" font-weight="800" text-anchor="middle" class="t-mono">{curr_len}d</text>
      <text x="45" y="56" fill="#a78bfa" font-size="7.2" font-weight="700" text-anchor="middle" class="t-mono">STREAK</text>
      <text x="45" y="102" fill="#cbd5e1" font-size="8.7" font-weight="600" text-anchor="middle" class="t-mono">VS RECORD</text>
      <text x="45" y="115" fill="#64748b" font-size="8" text-anchor="middle" class="t-mono">MAX: {data["longest_streak"]["length"]} DAYS</text>
    </g>

    <line x1="16" y1="178" x2="232" y2="178" stroke="#1e293b" stroke-width="1" />
    <text x="124" y="196" fill="#38bdf8" font-size="8.4" font-weight="600" text-anchor="middle" class="t-mono">
      {data["active_days_year"]} ACTIVE DAYS IN PAST 12M
    </text>
  </g>

  <!-- PANEL 3: 12-WEEK QUANTUM COUPLING LATTICE -->
  <g transform="translate(676, 62)">
    <rect x="0" y="0" width="212" height="210" rx="10" fill="#0b1120" stroke="#1e293b" stroke-width="1.2" />
    <text x="16" y="24" fill="#e2e8f0" font-size="10.5" font-weight="700" letter-spacing="1" class="t-mono">12-WK LATTICE</text>
    <text x="196" y="24" fill="#34d399" font-size="8.5" font-weight="700" text-anchor="end" class="t-mono">● LIVE</text>

    <g transform="translate(16, 36)">
      {"".join(lattice_svg)}
    </g>

    <!-- Legend -->
    <g transform="translate(16, 178)">
      <text x="0" y="4" fill="#64748b" font-size="7.5" class="t-mono">LESS</text>
      <circle cx="32" cy="1" r="3.2" fill="#111a2c" />
      <circle cx="44" cy="1" r="3.4" fill="#0e4a5f" />
      <circle cx="56" cy="1" r="3.6" fill="#0284c7" />
      <circle cx="68" cy="1" r="3.9" fill="#22d3ee" />
      <circle cx="80" cy="1" r="4.1" fill="#818cf8" />
      <text x="91" y="4" fill="#64748b" font-size="7.5" class="t-mono">MORE</text>
      <text x="180" y="4" fill="#818cf8" font-size="7.5" font-weight="700" text-anchor="end" class="t-mono">84D GRID</text>
    </g>

    <text x="106" y="198" fill="#64748b" font-size="7.8" font-weight="600" text-anchor="middle" class="t-mono">
      BEST DAY: {data["best_day"]["count"]} ({data["best_day"]["date"][5:] if data["best_day"]["date"] else "—"})
    </text>
  </g>

  <!-- BOTTOM SEAMLESS LIVE FEED TICKER -->
  <g transform="translate(32, 286)">
    <rect x="0" y="0" width="856" height="40" rx="8" fill="#090e18" stroke="#1e293b" stroke-width="1.2" />
    <rect x="0" y="0" width="124" height="40" rx="8" fill="#0f1829" />
    <rect x="116" y="0" width="8" height="40" fill="#0f1829" />
    <line x1="124" y1="0" x2="124" y2="40" stroke="#1e293b" stroke-width="1" />
    <circle cx="17" cy="20" r="3.5" fill="#22d3ee" class="dial-led-ping" />
    <text x="30" y="23.5" fill="#22d3ee" font-size="9.5" font-weight="700" letter-spacing="0.8" class="t-mono">LIVE EVENTS</text>

    <g clip-path="url(#ticker-window-clip)">
      <g class="ticker-move">
        <text x="140" y="23.5" fill="#cbd5e1" font-size="9.5" font-weight="500" class="t-mono">{feed_escaped}</text>
        <text x="{140 + est_width}" y="23.5" fill="#cbd5e1" font-size="9.5" font-weight="500" class="t-mono">{feed_escaped}</text>
      </g>
    </g>
  </g>
</svg>
'''


def render_contribution_graph(data: dict[str, Any]) -> str:
    weekly = data["weekly"][-52:]
    if not weekly:
        weekly = [{"start": "", "end": "", "count": 0, "days": []}]
    max_val = max((w["count"] for w in weekly), default=1) or 1
    # Round y-axis max up to a clean multiple of 4
    y_top = max(8, int(math.ceil(max_val / 4.0) * 4))

    plot_x0 = 44.0
    plot_w = 782.0
    plot_y0 = 26.0
    plot_h = 150.0
    baseline_y = plot_y0 + plot_h

    n = len(weekly)
    points: list[tuple[float, float]] = []
    for i, w in enumerate(weekly):
        x = plot_x0 + (i / max(n - 1, 1)) * plot_w
        y = baseline_y - (w["count"] / y_top) * plot_h
        points.append((x, y))

    spline = catmull_rom_path(points, baseline_y)
    area_path = f"{spline} L {points[-1][0]:.1f} {baseline_y:.1f} L {points[0][0]:.1f} {baseline_y:.1f} Z"

    # Y-axis grid ticks
    y_ticks_svg = []
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        val = int(round(y_top * frac))
        y = baseline_y - frac * plot_h
        stroke = "#1e293b" if frac == 0 else "#152136"
        dash = "" if frac == 0 else ' stroke-dasharray="3 3"'
        y_ticks_svg.append(
            f'<text x="{plot_x0 - 10:.1f}" y="{y + 3.5:.1f}" fill="#64748b" font-size="8.5" text-anchor="end" class="cg-font">{val}</text>'
            f'<line x1="{plot_x0:.1f}" y1="{y:.1f}" x2="{plot_x0 + plot_w:.1f}" y2="{y:.1f}" stroke="{stroke}" stroke-width="1"{dash} />'
        )

    # Top 3 well-separated peaks for callouts
    ranked = sorted(range(n), key=lambda idx: weekly[idx]["count"], reverse=True)
    chosen_peaks: list[int] = []
    for idx in ranked:
        if weekly[idx]["count"] <= 0:
            continue
        if all(abs(idx - c) >= 7 for c in chosen_peaks):
            chosen_peaks.append(idx)
        if len(chosen_peaks) == 3:
            break

    peaks_svg = []
    for p_i, idx in enumerate(sorted(chosen_peaks)):
        px, py = points[idx]
        cnt = weekly[idx]["count"]
        label = f"PEAK: {cnt}/WK"
        box_w = 78
        box_x = min(max(px - box_w / 2, plot_x0 + 4), plot_x0 + plot_w - box_w - 4)
        box_y = max(4.0, py - 26.0)
        delay = f"{p_i * 0.7:.1f}s"
        peaks_svg.append(
            f'<g transform="translate({px:.1f}, {py:.1f})">'
            f'<circle cx="0" cy="0" r="4" fill="none" stroke="#22d3ee" stroke-width="1.4" opacity="0.8">'
            f'<animate attributeName="r" values="4;14" dur="2.2s" begin="{delay}" repeatCount="indefinite" />'
            f'<animate attributeName="opacity" values="0.9;0" dur="2.2s" begin="{delay}" repeatCount="indefinite" />'
            f'</circle>'
            f'<circle cx="0" cy="0" r="4.5" fill="#22d3ee" filter="url(#cg-glow)" />'
            f'<circle cx="0" cy="0" r="2" fill="#ffffff" />'
            f'</g>'
            f'<g transform="translate({box_x:.1f}, {box_y:.1f})">'
            f'<rect x="0" y="0" width="{box_w}" height="17" rx="4" fill="#091525" stroke="#22d3ee" stroke-width="0.9" />'
            f'<text x="{box_w / 2:.1f}" y="11.5" fill="#67e8f9" font-size="8" font-weight="700" text-anchor="middle" class="cg-font">{label}</text>'
            f'</g>'
        )

    # Month X-axis labels (every ~8 weeks, avoiding overlap)
    x_labels_svg = []
    seen_months = set()
    for i, w in enumerate(weekly):
        if i % 6 == 0 or i == n - 1:
            lbl = "NOW" if i == n - 1 else fmt_axis_month(w["start"])
            if lbl and lbl not in seen_months:
                seen_months.add(lbl)
                x = plot_x0 + (i / max(n - 1, 1)) * plot_w
                anchor = "end" if i == n - 1 else ("start" if i == 0 else "middle")
                fill = "#22d3ee" if i == n - 1 else "#64748b"
                weight = "700" if i == n - 1 else "600"
                x_labels_svg.append(
                    f'<text x="{x:.1f}" y="194" fill="{fill}" font-size="8.2" font-weight="{weight}" text-anchor="{anchor}" class="cg-font">{html.escape(lbl)}</text>'
                )

    # Mini 52-week heatmap strip inside the same card!
    cell = 11.4
    gap = 3.2
    hm_x0 = 44.0
    hm_y0 = 212.0
    hm_svg = []
    total_hm_w = len(weekly) * (cell + gap) - gap
    # Center / fit cleanly across plot_w
    step_x = plot_w / max(len(weekly), 1)
    cell_w = max(8.0, min(12.2, step_x - 2.6))
    for wi, w in enumerate(weekly):
        wx = hm_x0 + wi * step_x
        w_days = w.get("days", [])
        for di, d in enumerate(w_days[:7]):
            wy = hm_y0 + di * 13.0
            fill, op = heat_color(d.get("level", 0) if d.get("date") else 0)
            hm_svg.append(
                f'<rect x="{wx:.1f}" y="{wy:.1f}" width="{cell_w:.1f}" height="10.2" rx="2.4" fill="{fill}" opacity="{op}" />'
            )

    epoch_text = f"{fmt_short_date(data['first_contrib']).upper()} – PRESENT"

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 426" width="100%" height="100%" role="img" aria-label="1-Year GitHub Contribution Graph and Heatmap for {USERNAME}">
  <defs>
    <pattern id="cg-grid" width="24" height="24" patternUnits="userSpaceOnUse">
      <path d="M 24 0 L 0 0 0 24" fill="none" stroke="#131c2e" stroke-width="0.75" opacity="0.55" />
      <circle cx="24" cy="0" r="1.0" fill="#22d3ee" opacity="0.22" />
    </pattern>

    <linearGradient id="cg-area-grad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#22d3ee" stop-opacity="0.38" />
      <stop offset="58%" stop-color="#38bdf8" stop-opacity="0.12" />
      <stop offset="100%" stop-color="#060911" stop-opacity="0" />
    </linearGradient>

    <linearGradient id="cg-line-grad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#22d3ee" />
      <stop offset="45%" stop-color="#38bdf8" />
      <stop offset="78%" stop-color="#818cf8" />
      <stop offset="100%" stop-color="#f472b6" />
    </linearGradient>

    <linearGradient id="cg-border-grad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#22d3ee" stop-opacity="0.5" />
      <stop offset="50%" stop-color="#1e293b" stop-opacity="0.9" />
      <stop offset="100%" stop-color="#38bdf8" stop-opacity="0.5" />
    </linearGradient>

    <filter id="cg-glow" x="-30%" y="-30%" width="160%" height="160%">
      <feGaussianBlur stdDeviation="3" result="blur" />
      <feMerge>
        <feMergeNode in="blur" />
        <feMergeNode in="SourceGraphic" />
      </feMerge>
    </filter>

    <style>
      .cg-font {{ font-family: {MONO_FONT}; }}

      @keyframes cgScanner {{
        0% {{ transform: translateX({plot_x0:.1f}px); opacity: 0; }}
        6% {{ opacity: 0.9; }}
        94% {{ opacity: 0.9; }}
        100% {{ transform: translateX({plot_x0 + plot_w:.1f}px); opacity: 0; }}
      }}
      .cg-scanner {{ animation: cgScanner 6.5s cubic-bezier(0.4, 0, 0.2, 1) infinite; }}

      @keyframes cgLineDraw {{
        from {{ stroke-dashoffset: 2200; }}
        to {{ stroke-dashoffset: 0; }}
      }}
      .cg-main-line {{
        stroke-dasharray: 2200;
        animation: cgLineDraw 2.6s ease-out forwards;
      }}

      @keyframes cgBeacon {{
        0%, 100% {{ opacity: 1; }}
        50% {{ opacity: 0.25; }}
      }}
      .cg-beacon {{ animation: cgBeacon 1.3s ease-in-out infinite; }}
    </style>
  </defs>

  <!-- Container -->
  <rect x="10" y="10" width="900" height="406" rx="14" fill="#060911" stroke="url(#cg-border-grad)" stroke-width="1.6" />
  <rect x="12" y="12" width="896" height="402" rx="12" fill="url(#cg-grid)" />

  <!-- Corner Brackets -->
  <path d="M 16 32 L 16 16 L 32 16" fill="none" stroke="#22d3ee" stroke-width="2.2" />
  <path d="M 904 32 L 904 16 L 888 16" fill="none" stroke="#22d3ee" stroke-width="2.2" />
  <path d="M 16 394 L 16 410 L 32 410" fill="none" stroke="#22d3ee" stroke-width="2.2" />
  <path d="M 904 394 L 904 410 L 888 410" fill="none" stroke="#22d3ee" stroke-width="2.2" />

  <!-- Header Bar -->
  <g transform="translate(34, 34)">
    <circle cx="6" cy="7" r="4.5" fill="#22d3ee" class="cg-beacon" filter="url(#cg-glow)" />
    <text x="20" y="11" fill="#22d3ee" font-size="11.5" font-weight="700" letter-spacing="1.4" class="cg-font">
      {USERNAME.upper()} // 52-WEEK CONTRIBUTION WAVEFORM &amp; HEATMAP
    </text>

    <g transform="translate(498, -5)">
      <rect x="0" y="0" width="166" height="23" rx="6" fill="#22d3ee" fill-opacity="0.14" stroke="#22d3ee" stroke-width="0.95" />
      <text x="83" y="15" fill="#67e8f9" font-size="9.5" font-weight="800" text-anchor="middle" class="cg-font">
        {data["total_year"]} IN LAST 12M
      </text>
    </g>

    <g transform="translate(674, -5)">
      <rect x="0" y="0" width="178" height="23" rx="6" fill="#0d182b" stroke="#263c5e" stroke-width="0.95" />
      <text x="89" y="15" fill="#38bdf8" font-size="9" font-weight="700" text-anchor="middle" class="cg-font">
        {data["total_all"]} ALL-TIME TOTAL
      </text>
    </g>
  </g>

  <!-- Inner Substrate -->
  <g transform="translate(36, 68)">
    <rect x="0" y="0" width="848" height="314" rx="10" fill="#0b1120" stroke="#1e293b" stroke-width="1.2" />

    {"".join(y_ticks_svg)}

    <!-- Area + Spline -->
    <path d="{area_path}" fill="url(#cg-area-grad)" />
    <path d="{spline}" fill="none" stroke="url(#cg-line-grad)" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" class="cg-main-line" filter="url(#cg-glow)" />

    <!-- Laser Scanner -->
    <g class="cg-scanner">
      <line x1="0" y1="{plot_y0:.1f}" x2="0" y2="{baseline_y:.1f}" stroke="#22d3ee" stroke-width="1.5" opacity="0.7" filter="url(#cg-glow)" />
      <polygon points="0,{plot_y0:.1f} -3.5,{plot_y0 - 5:.1f} 3.5,{plot_y0 - 5:.1f}" fill="#22d3ee" />
      <polygon points="0,{baseline_y:.1f} -3.5,{baseline_y + 5:.1f} 3.5,{baseline_y + 5:.1f}" fill="#22d3ee" />
    </g>

    {"".join(peaks_svg)}
    {"".join(x_labels_svg)}

    <!-- Divider -->
    <line x1="20" y1="204" x2="828" y2="204" stroke="#172235" stroke-width="1" />

    <!-- Heatmap Y labels -->
    <text x="34" y="232" fill="#475569" font-size="7" text-anchor="end" class="cg-font">MON</text>
    <text x="34" y="258" fill="#475569" font-size="7" text-anchor="end" class="cg-font">WED</text>
    <text x="34" y="284" fill="#475569" font-size="7" text-anchor="end" class="cg-font">FRI</text>

    {"".join(hm_svg)}
  </g>

  <!-- Footer -->
  <g transform="translate(36, 398)">
    <circle cx="3" cy="-3" r="2.8" fill="#22d3ee" class="cg-beacon" />
    <text x="14" y="0" fill="#64748b" font-size="9.2" font-weight="600" class="cg-font">
      EPOCH: {html.escape(epoch_text)} • BEST DAY: {data["best_day"]["count"]} COMMITS ({html.escape(fmt_short_date(data["best_day"]["date"]).upper())})
    </text>
    <text x="848" y="0" fill="#22d3ee" font-size="9.2" font-weight="700" text-anchor="end" class="cg-font">
      SOURCE: GITHUB LIVE API ◆
    </text>
  </g>
</svg>
'''


def render_streak_metrics(data: dict[str, Any]) -> str:
    curr = data["curr_streak"]
    lng = data["longest_streak"]
    if curr["length"] == 0:
        curr_span = "READY FOR NEXT COMMIT"
    elif curr["start"] == curr["end"]:
        curr_span = fmt_short_date(curr["start"])
    else:
        curr_span = f"{fmt_short_date(curr['start'])} – {fmt_short_date(curr['end'])}"
    curr_unit = "DAY ACTIVE" if curr["length"] == 1 else "DAYS ACTIVE"
    if lng["length"] == 0:
        long_span = "—"
    elif lng["start"] == lng["end"]:
        long_span = fmt_short_date(lng["start"])
    else:
        long_span = f"{fmt_short_date(lng['start'])} – {fmt_short_date(lng['end'])}"

    # Stacked language bar
    bar_w = 186.0
    lang_bars = []
    lang_legend = []
    cursor_x = 0.0
    for idx, (name, count, frac) in enumerate(data["top_langs"][:4]):
        color = LANG_COLORS.get(name, "#94a3b8")
        seg_w = max(8.0, frac * bar_w)
        if idx == min(len(data["top_langs"]), 4) - 1:
            seg_w = max(4.0, bar_w - cursor_x)
        lang_bars.append(
            f'<rect x="{cursor_x:.1f}" y="0" width="{seg_w:.1f}" height="8" fill="{color}" />'
        )
        cursor_x += seg_w
        short = name.replace("Jupyter Notebook", "Notebooks")
        row = idx // 2
        col = idx % 2
        lx = col * 96
        ly = row * 15
        lang_legend.append(
            f'<g transform="translate({lx}, {ly})">'
            f'<circle cx="3" cy="-3" r="3" fill="{color}" />'
            f'<text x="10" y="0" fill="#cbd5e1" font-size="8.0" font-weight="600" class="st-font">{html.escape(short)} {frac * 100:.0f}%</text>'
            f'</g>'
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 206" width="100%" height="100%" role="img" aria-label="Live GitHub Streak and Repository Metrics for {USERNAME}">
  <defs>
    <pattern id="st-grid" width="22" height="22" patternUnits="userSpaceOnUse">
      <path d="M 22 0 L 0 0 0 22" fill="none" stroke="#131c2e" stroke-width="0.75" opacity="0.55" />
      <circle cx="22" cy="0" r="1.0" fill="#22d3ee" opacity="0.22" />
    </pattern>

    <linearGradient id="st-border-grad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#22d3ee" stop-opacity="0.5" />
      <stop offset="50%" stop-color="#1e293b" stop-opacity="0.9" />
      <stop offset="100%" stop-color="#818cf8" stop-opacity="0.5" />
    </linearGradient>

    <clipPath id="lang-bar-clip">
      <rect x="0" y="0" width="{bar_w:.0f}" height="8" rx="4" />
    </clipPath>

    <filter id="st-glow-c" x="-30%" y="-30%" width="160%" height="160%">
      <feGaussianBlur stdDeviation="2.6" result="blur" />
      <feMerge>
        <feMergeNode in="blur" />
        <feMergeNode in="SourceGraphic" />
      </feMerge>
    </filter>

    <filter id="st-glow-p" x="-30%" y="-30%" width="160%" height="160%">
      <feGaussianBlur stdDeviation="2.6" result="blur" />
      <feMerge>
        <feMergeNode in="blur" />
        <feMergeNode in="SourceGraphic" />
      </feMerge>
    </filter>

    <style>
      .st-font {{ font-family: {MONO_FONT}; }}

      @keyframes stFlame {{
        0%, 100% {{ transform: scale(1); opacity: 0.92; }}
        50% {{ transform: scale(1.08); opacity: 1; }}
      }}
      .flame-core {{
        transform-box: fill-box;
        transform-origin: center bottom;
        animation: stFlame 2s ease-in-out infinite;
      }}

      @keyframes stBeacon {{
        0%, 100% {{ opacity: 1; }}
        50% {{ opacity: 0.25; }}
      }}
      .beacon-st {{ animation: stBeacon 1.3s ease-in-out infinite; }}
    </style>
  </defs>

  <!-- Outer Frame -->
  <rect x="10" y="10" width="900" height="186" rx="14" fill="#060911" stroke="url(#st-border-grad)" stroke-width="1.6" />
  <rect x="12" y="12" width="896" height="182" rx="12" fill="url(#st-grid)" />

  <!-- Corner Brackets -->
  <path d="M 16 30 L 16 16 L 30 16" fill="none" stroke="#22d3ee" stroke-width="2.2" />
  <path d="M 904 30 L 904 16 L 890 16" fill="none" stroke="#22d3ee" stroke-width="2.2" />
  <path d="M 16 176 L 16 190 L 30 190" fill="none" stroke="#22d3ee" stroke-width="2.2" />
  <path d="M 904 176 L 904 190 L 890 190" fill="none" stroke="#22d3ee" stroke-width="2.2" />

  <!-- CARD 1: CURRENT STREAK -->
  <g transform="translate(26, 26)">
    <rect x="0" y="0" width="204" height="154" rx="10" fill="#0b1120" stroke="#1e293b" stroke-width="1.2" />
    <rect x="0" y="0" width="4" height="154" rx="2" fill="#22d3ee" />
    <rect x="14" y="13" width="118" height="19" rx="4" fill="#22d3ee" fill-opacity="0.12" stroke="#22d3ee" stroke-width="0.75" />
    <text x="73" y="26" fill="#22d3ee" font-size="8.2" font-weight="700" text-anchor="middle" class="st-font">CURRENT STREAK</text>

    <g transform="translate(14, 48)">
      <circle cx="28" cy="28" r="24" fill="none" stroke="#162032" stroke-width="3" />
      <circle cx="28" cy="28" r="24" fill="none" stroke="#22d3ee" stroke-width="3" stroke-dasharray="36 18" filter="url(#st-glow-c)">
        <animateTransform attributeName="transform" type="rotate" from="0 28 28" to="360 28 28" dur="8s" repeatCount="indefinite" />
      </circle>
      <g class="flame-core">
        <path d="M 28 14 C 31.5 20, 38 24, 38 32 C 38 38.5, 33 43, 28 43 C 23 43, 18 38.5, 18 32 C 18 25.5, 23 21.5, 28 14 Z" fill="#22d3ee" />
        <path d="M 28 21 C 30.5 25, 34 28, 34 33.5 C 34 37, 31 39.5, 28 39.5 C 25 39.5, 22 37, 22 33.5 C 22 29, 25 25.5, 28 21 Z" fill="#f8fafc" opacity="0.88" />
      </g>
    </g>

    <text x="82" y="84" fill="#22d3ee" font-size="38" font-weight="800" class="st-font">{curr["length"]}</text>
    <text x="82" y="102" fill="#cbd5e1" font-size="9.5" font-weight="700" class="st-font">{curr_unit}</text>
    <line x1="14" y1="122" x2="190" y2="122" stroke="#1e293b" stroke-width="1" />
    <circle cx="20" cy="137" r="2.7" fill="#22d3ee" class="beacon-st" />
    <text x="30" y="140" fill="#94a3b8" font-size="7.6" font-weight="600" class="st-font">{html.escape(curr_span)}</text>
  </g>

  <!-- CARD 2: TOTAL CONTRIBUTIONS -->
  <g transform="translate(246, 26)">
    <rect x="0" y="0" width="204" height="154" rx="10" fill="#0b1120" stroke="#1e293b" stroke-width="1.2" />
    <rect x="0" y="0" width="4" height="154" rx="2" fill="#818cf8" />
    <rect x="14" y="13" width="132" height="19" rx="4" fill="#818cf8" fill-opacity="0.12" stroke="#818cf8" stroke-width="0.75" />
    <text x="80" y="26" fill="#a78bfa" font-size="8.2" font-weight="700" text-anchor="middle" class="st-font">TOTAL CONTRIBUTIONS</text>

    <g transform="translate(14, 48)">
      <circle cx="28" cy="28" r="24" fill="none" stroke="#1b1838" stroke-width="3" />
      <circle cx="28" cy="28" r="24" fill="none" stroke="#818cf8" stroke-width="3" stroke-dasharray="58 32" filter="url(#st-glow-p)">
        <animateTransform attributeName="transform" type="rotate" from="0 28 28" to="360 28 28" dur="9s" repeatCount="indefinite" />
      </circle>
      <circle cx="28" cy="28" r="16" fill="none" stroke="#c4b5fd" stroke-width="2" stroke-dasharray="36 24">
        <animateTransform attributeName="transform" type="rotate" from="360 28 28" to="0 28 28" dur="6s" repeatCount="indefinite" />
      </circle>
      <circle cx="28" cy="28" r="4" fill="#818cf8" class="beacon-st" />
    </g>

    <text x="80" y="84" fill="#f8fafc" font-size="34" font-weight="800" class="st-font">{data["total_all"]}</text>
    <text x="82" y="102" fill="#cbd5e1" font-size="9.5" font-weight="700" class="st-font">ALL-TIME</text>
    <line x1="14" y1="122" x2="190" y2="122" stroke="#1e293b" stroke-width="1" />
    <circle cx="20" cy="137" r="2.7" fill="#818cf8" class="beacon-st" />
    <text x="30" y="140" fill="#a78bfa" font-size="7.6" font-weight="600" class="st-font">SINCE {html.escape(fmt_short_date(data["first_contrib"]).upper())}</text>
  </g>

  <!-- CARD 3: LONGEST STREAK -->
  <g transform="translate(466, 26)">
    <rect x="0" y="0" width="204" height="154" rx="10" fill="#0b1120" stroke="#1e293b" stroke-width="1.2" />
    <rect x="0" y="0" width="4" height="154" rx="2" fill="#38bdf8" />
    <rect x="14" y="13" width="118" height="19" rx="4" fill="#38bdf8" fill-opacity="0.12" stroke="#38bdf8" stroke-width="0.75" />
    <text x="73" y="26" fill="#38bdf8" font-size="8.2" font-weight="700" text-anchor="middle" class="st-font">LONGEST STREAK</text>

    <g transform="translate(14, 48)">
      <circle cx="28" cy="28" r="24" fill="none" stroke="#102538" stroke-width="2.6" />
      <circle cx="28" cy="28" r="24" fill="none" stroke="#38bdf8" stroke-width="2.6" stroke-dasharray="28 20">
        <animateTransform attributeName="transform" type="rotate" from="0 28 28" to="360 28 28" dur="11s" repeatCount="indefinite" />
      </circle>
      <line x1="28" y1="8" x2="28" y2="48" stroke="#1e3a5f" stroke-width="1.1" />
      <line x1="8" y1="28" x2="48" y2="28" stroke="#1e3a5f" stroke-width="1.1" />
      <circle cx="28" cy="28" r="4" fill="#38bdf8" class="beacon-st" />
    </g>

    <text x="82" y="84" fill="#38bdf8" font-size="38" font-weight="800" class="st-font">{lng["length"]}</text>
    <text x="82" y="102" fill="#cbd5e1" font-size="9.5" font-weight="700" class="st-font">DAY RECORD</text>
    <line x1="14" y1="122" x2="190" y2="122" stroke="#1e293b" stroke-width="1" />
    <circle cx="20" cy="137" r="2.7" fill="#38bdf8" class="beacon-st" />
    <text x="30" y="140" fill="#94a3b8" font-size="7.4" font-weight="600" class="st-font">{html.escape(long_span)}</text>
  </g>

  <!-- CARD 4: REPO & LANGUAGE MATRIX -->
  <g transform="translate(686, 26)">
    <rect x="0" y="0" width="208" height="154" rx="10" fill="#0b1120" stroke="#1e293b" stroke-width="1.2" />
    <rect x="0" y="0" width="4" height="154" rx="2" fill="#f472b6" />
    <rect x="14" y="13" width="128" height="19" rx="4" fill="#f472b6" fill-opacity="0.12" stroke="#f472b6" stroke-width="0.75" />
    <text x="78" y="26" fill="#f472b6" font-size="8.2" font-weight="700" text-anchor="middle" class="st-font">CODEBASE MATRIX</text>

    <g transform="translate(14, 58)">
      <text x="0" y="0" fill="#f8fafc" font-size="20" font-weight="800" class="st-font">{data["public_repos"]}</text>
      <text x="0" y="13" fill="#64748b" font-size="7.4" font-weight="700" class="st-font">REPOS</text>

      <text x="66" y="0" fill="#22d3ee" font-size="20" font-weight="800" class="st-font">{data["stars"]}</text>
      <text x="66" y="13" fill="#64748b" font-size="7.4" font-weight="700" class="st-font">STARS</text>

      <text x="128" y="0" fill="#a78bfa" font-size="20" font-weight="800" class="st-font">{data["followers"]}</text>
      <text x="128" y="13" fill="#64748b" font-size="7.4" font-weight="700" class="st-font">FOLLOW</text>
    </g>

    <!-- Stacked Language Bar -->
    <g transform="translate(12, 88)">
      <rect x="0" y="0" width="{bar_w:.0f}" height="8" rx="4" fill="#162032" />
      <g clip-path="url(#lang-bar-clip)">
        {"".join(lang_bars)}
      </g>
    </g>

    <!-- Language Legend -->
    <g transform="translate(14, 118)">
      {"".join(lang_legend)}
    </g>
  </g>
</svg>
'''


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    data = fetch_telemetry()

    outputs = {
        ASSETS_DIR / "activity_telemetry.svg": render_activity_telemetry(data),
        ASSETS_DIR / "contribution_graph.svg": render_contribution_graph(data),
        ASSETS_DIR / "streak_metrics.svg": render_streak_metrics(data),
    }
    for path, svg in outputs.items():
        path.write_text(svg, encoding="utf-8")
        print(f"Wrote {path.relative_to(REPO_ROOT)} ({len(svg):,} bytes)")

    print(
        f"Summary: total={data['total_all']} | 12m={data['total_year']} | "
        f"curr_streak={data['curr_streak']['length']}d | "
        f"longest={data['longest_streak']['length']}d | "
        f"repos={data['public_repos']} | stars={data['stars']} | "
        f"followers={data['followers']}"
    )


if __name__ == "__main__":
    main()
