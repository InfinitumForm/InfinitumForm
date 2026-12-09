"""Publish only aggregate GitHub profile metrics, in light and dark SVGs."""
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
LOGIN = "InfinitumForm"
ENDPOINT = "https://api.github.com/graphql"
PROFILE_QUERY = """query ProfileMetrics($from: DateTime!, $to: DateTime!) {
  viewer {
    login
    createdAt
    repositories(privacy: PUBLIC, ownerAffiliations: OWNER) { totalCount }
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date weekday contributionCount contributionLevel } }
      }
      totalCommitContributions
      totalPullRequestContributions
      totalPullRequestReviewContributions
      restrictedContributionsCount
    }
  }
}"""
HISTORY_QUERY = """query HistoricalMetrics($from: DateTime!, $to: DateTime!) {
  viewer {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar { totalContributions }
    }
  }
}"""
PALETTES = {
    "light": ("#ffffff", "#d2d8dc", "#203B4E", "#506574",
              ("#edf1f2", "#cdeeed", "#83dcdb", "#07BAB9", "#203B4E")),
    "dark": ("#161b22", "#30363d", "#e6edf3", "#9eacba",
             ("#212830", "#174348", "#246b70", "#07BAB9", "#83dcdb")),
}
LEVELS = ("NONE", "FIRST_QUARTILE", "SECOND_QUARTILE", "THIRD_QUARTILE", "FOURTH_QUARTILE")


def count(value):
    """Reject missing or invalid numbers instead of publishing invented zeros."""
    if type(value) is not int or value < 0:
        raise ValueError("Invalid contribution count.")
    return value


def timestamp(value):
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def midnight(day):
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)


def graphql(token, query, start, end):
    """Request numeric aggregates only. Never log API responses or credentials."""
    request = Request(
        ENDPOINT,
        data=json.dumps({"query": query, "variables": {
            "from": timestamp(start), "to": timestamp(end)
        }}).encode("utf-8"),
        headers={"Authorization": "Bearer " + token,
                 "Content-Type": "application/json",
                 "User-Agent": "InfinitumForm-profile-metrics"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=45) as response:
            scope_header = response.headers.get("X-OAuth-Scopes")
            if scope_header is not None:
                scopes = {scope.strip() for scope in scope_header.split(",") if scope.strip()}
                if scopes != {"read:user"}:
                    raise RuntimeError("Expected a classic PAT with only read:user scope.")
            payload = json.load(response)
    except HTTPError as error:
        raise RuntimeError(f"GitHub API HTTP {error.code}; check token expiry and permissions.") from None
    except URLError:
        raise RuntimeError("GitHub API connection failed.") from None
    if payload.get("errors") or not isinstance(payload.get("data", {}).get("viewer"), dict):
        raise RuntimeError("GitHub GraphQL returned incomplete data.")
    return payload["data"]["viewer"]


def fetch_metrics(token, now):
    """Collect one rolling 365-day range and non-overlapping calendar years."""
    today = now.date()
    first_day = today - timedelta(days=364)
    viewer = graphql(token, PROFILE_QUERY, midnight(first_day), now)
    if viewer["login"].casefold() != LOGIN.casefold():
        raise RuntimeError("PROFILE_METRICS_TOKEN belongs to a different account.")
    created = datetime.fromisoformat(viewer["createdAt"].replace("Z", "+00:00")).astimezone(timezone.utc)
    if not 2008 <= created.year <= today.year:
        raise ValueError("Unexpected GitHub account creation year.")
    collection = viewer["contributionsCollection"]
    calendar = collection["contributionCalendar"]
    annual = count(calendar["totalContributions"])
    days = {}
    for week in calendar["weeks"]:
        for entry in week["contributionDays"]:
            day = date.fromisoformat(entry["date"])
            if not first_day <= day <= today:
                continue
            if day in days or entry["contributionLevel"] not in LEVELS:
                raise ValueError("Invalid contribution calendar.")
            days[day] = (count(entry["contributionCount"]), LEVELS.index(entry["contributionLevel"]))
    if sum(value for value, _ in days.values()) != annual:
        raise ValueError("Calendar totals disagree; previous SVGs retained.")
    years = {}
    # Full calendar years are queried independently; the current year ends now.
    for year in range(created.year, today.year + 1):
        start = max(midnight(date(year, 1, 1)), created)
        end = now if year == today.year else midnight(date(year + 1, 1, 1)) - timedelta(seconds=1)
        if start > end:
            continue
        history = graphql(token, HISTORY_QUERY, start, end)
        years[year] = count(history["contributionsCollection"]["contributionCalendar"]["totalContributions"])
    if not years or sum(years.values()) < annual:
        raise ValueError("Historical totals disagree; previous SVGs retained.")
    return {
        "created_year": created.year,
        "annual": annual,
        "commits": count(collection["totalCommitContributions"]),
        "pull_requests": count(collection["totalPullRequestContributions"]),
        "reviews": count(collection["totalPullRequestReviewContributions"]),
        # Restricted means inaccessible to this token, not all private activity.
        "restricted": count(collection["restrictedContributionsCount"]),
        "public_repos": count(viewer["repositories"]["totalCount"]),
        "active_days": sum(value > 0 for value, _ in days.values()),
        "first_day": first_day,
        "today": today,
        "days": days,
        "years": years,
    }


def render(data, theme, now):
    """Render only validated counts, dates, and fixed labels; no repository details."""
    background, border, primary, muted, heat = PALETTES[theme]
    years = data["years"]
    # Preserve the brand palette and 960px layout from Adaptive Edition.
    chart_rows = (len(years) + 11) // 12
    height = 389 + 112 * chart_rows
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="960" height="{height}" viewBox="0 0 960 {height}" role="img" aria-label="GitHub contribution metrics">',
             f'<rect x="1" y="1" width="958" height="{height-2}" rx="8" fill="{background}" stroke="{border}"/>',
             '<g font-family="Arial,Helvetica,sans-serif">',
             '<rect x="28" y="18" width="24" height="3" fill="#07BAB9"/>']

    def text(x, y, value, size=12, color=muted, weight=400, anchor="start"):
        parts.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">{value}</text>')

    text(28, 43, "Engineering activity", 22, primary, 600)
    text(28, 62, "Public + private activity available through GitHub", 12)
    metrics = [
        (sum(years.values()), "LIFETIME CONTRIBUTIONS"),
        (data["annual"], "CONTRIBUTIONS / 365 DAYS"),
        (data["commits"], "COMMIT CONTRIBUTIONS / 365D"),
        (data["active_days"], "ACTIVE DAYS / 365 DAYS"),
        (data["pull_requests"], "PULL REQUESTS / 365 DAYS"),
        (data["reviews"], "PR REVIEWS / 365 DAYS"),
        (data["public_repos"], "PUBLIC REPOSITORIES"),
        (data["created_year"], "GITHUB MEMBER SINCE"),
    ]
    for i, (value, label) in enumerate(metrics):
        x, y = 28 + (i % 4) * 228, 97 + (i // 4) * 65
        if i % 4:
            parts.append(f'<path d="M{x-10} {y-24}V{y+23}" stroke="{border}"/>')
        text(x, y, str(value) if i == 7 else f"{value:,}", 25, primary, 700)
        text(x, y+20, label, 10)
    text(28, 211, "Contribution calendar / last 365 days (UTC)")
    # Align columns to Sundays and retain empty cells for missing dates.
    first = data["first_day"]
    sunday = first - timedelta(days=(first.weekday()+1) % 7)
    for offset in range((data["today"]-first).days+1):
        day = first + timedelta(days=offset)
        column, row = divmod((day-sunday).days, 7)
        if day not in data["days"]:
            continue
        _, level = data["days"][day]
        parts.append(f'<rect x="{28+column*16.8:.1f}" y="{223+row*13}" width="12" height="10" rx="2" fill="{heat[level]}"/>')
    text(28, 331, "Contributions by calendar year", 15, primary, 600)
    max_count = max(1, max(years.values()))
    for i, (year, value) in enumerate(sorted(years.items())):
        row, column = divmod(i, 12)
        center = 65 + column * 75.5
        base = 421 + row * 112
        bar = 52 * value / max_count
        parts.append(f'<rect x="{center-17:.1f}" y="{base-bar:.1f}" width="34" height="{bar:.1f}" rx="2" fill="#07BAB9"/>')
        text(f"{center:.1f}", f"{base-bar-6:.1f}", f"{value:,}", 10, primary, 600, "middle")
        text(f"{center:.1f}", base+15, year, 10, muted, 400, "middle")
    footer_y = height - 26
    text(28, footer_y-16, "Totals follow GitHub contribution rules; inaccessible activity may be anonymized or excluded.", 11)
    text(28, footer_y, "Updated " + now.strftime("%Y-%m-%d %H:%M UTC"), 11)
    if data["restricted"]:
        text(932, footer_y, f'{data["restricted"]:,} restricted contributions reported / 365D', 10, muted, 400, "end")
    parts.append("</g></svg>")
    return "\n".join(parts) + "\n"


def main():
    token = os.environ.get("PROFILE_METRICS_TOKEN", "").strip()
    if not token:
        raise RuntimeError("Missing PROFILE_METRICS_TOKEN repository secret.")
    if not token.startswith("ghp_"):
        raise RuntimeError("Expected a classic GitHub personal access token.")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    data = fetch_metrics(token, now)
    # Fetch and validate everything before modifying any generated asset.
    variants = {theme: render(data, theme, now) for theme in PALETTES}
    for svg in variants.values():
        ElementTree.fromstring(svg)
    for theme, svg in variants.items():
        target = ROOT / "assets" / f"activity-{theme}.svg"
        temporary = target.with_suffix(".svg.tmp")
        temporary.write_text(svg, encoding="utf-8")
        temporary.replace(target)
    print("Both aggregate profile SVGs generated successfully.")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as error:
        sys.exit(str(error))
    except Exception:
        # Do not expose unexpected response fields or exception payloads in public logs.
        sys.exit("Metrics generation failed; no updated SVGs will be committed.")
