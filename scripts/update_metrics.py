"""Generate a self-hosted SVG from GitHub GraphQL contribution data."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
QUERY = '''query($login: String!) {
  user(login: $login) {
    repositories(privacy: PUBLIC, ownerAffiliations: OWNER) { totalCount }
    followers { totalCount }
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date weekday contributionCount contributionLevel } }
      }
      totalCommitContributions
      totalPullRequestContributions
    }
  }
}'''


def fetch_metrics():
    """Fail without replacing the previous SVG if the API returns an error."""
    request = Request(
        'https://api.github.com/graphql',
        data=json.dumps({'query': QUERY, 'variables': {'login': 'InfinitumForm'}}).encode(),
        headers={'Authorization': 'Bearer ' + os.environ['GITHUB_TOKEN'],
                 'Content-Type': 'application/json', 'User-Agent': 'InfinitumForm-profile'},
        method='POST',
    )
    with urlopen(request, timeout=40) as response:
        payload = json.load(response)
    if payload.get('errors') or not payload.get('data', {}).get('user'):
        raise RuntimeError('GitHub GraphQL did not return complete user data.')
    return payload['data']['user']


def render(user=None, theme="light"):
    """Render fixed-width metrics and a contribution calendar without external libraries."""
    if theme not in ("light", "dark"):
        raise ValueError("Unsupported theme.")
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="960" height="310" viewBox="0 0 960 310" role="img" aria-label="GitHub activity metrics">',
             '<rect x="1" y="1" width="958" height="308" rx="8" fill="#ffffff" stroke="#d2d8dc"/>',
             '<g font-family="Arial,Helvetica,sans-serif">',
             '<rect x="28" y="18" width="24" height="3" fill="#07BAB9"/>',
             '<text x="28" y="43" fill="#203B4E" font-size="22" font-weight="600">Engineering activity</text>']
    collection = user['contributionsCollection'] if user else None
    calendar = collection['contributionCalendar'] if collection else None
    values = [calendar['totalContributions'], collection['totalCommitContributions'],
              collection['totalPullRequestContributions'], user['repositories']['totalCount']] if user else [None] * 4
    labels = ['CONTRIBUTIONS / YEAR', 'COMMITS / YEAR', 'PULL REQUESTS / YEAR', 'PUBLIC REPOSITORIES']
    for index, (label, value) in enumerate(zip(labels, values)):
        x = 28 + index * 228
        if index:
            parts.append(f'<path d="M{x-10} 64V124" stroke="#d2d8dc"/>')
        display = f'{value:,}' if value is not None else 'Pending'
        parts.append(f'<text x="{x}" y="91" fill="#203B4E" font-size="25" font-weight="700">{display}</text>')
        parts.append(f'<text x="{x}" y="115" fill="#506574" font-size="11">{label}</text>')
    parts.append('<text x="28" y="150" fill="#506574" font-size="12">Contribution calendar / last 12 months</text>')
    colors = {'NONE': '#edf1f2', 'FIRST_QUARTILE': '#cdeeed', 'SECOND_QUARTILE': '#83dcdb',
              'THIRD_QUARTILE': '#07BAB9', 'FOURTH_QUARTILE': '#203B4E'}
    if calendar:
        for week_index, week in enumerate(calendar['weeks'][-54:]):
            for day in week['contributionDays']:
                x, y = 28 + week_index * 16.8, 163 + int(day['weekday']) * 16
                color = colors[day['contributionLevel']]
                parts.append(f'<rect x="{x:.1f}" y="{y}" width="12" height="12" rx="2" fill="{color}"/>')
        status = 'Updated ' + datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    else:
        parts.append('<text x="28" y="213" fill="#506574" font-size="15">Run the GitHub Actions workflow to load actual activity.</text>')
        status = 'Awaiting first successful workflow run'
    parts.append(f'<text x="28" y="291" fill="#506574" font-size="11">{status}</text>')
    parts.append('</g></svg>')
    svg = '\n'.join(parts) + '\n'
    if theme == "dark":
        palette = {
            "#ffffff": "#161b22",
            "#d2d8dc": "#30363d",
            "#203B4E": "#e6edf3",
            "#506574": "#9eacba",
            "#edf1f2": "#212830",
            "#cdeeed": "#174348",
            "#83dcdb": "#246b70",
            "#07BAB9": "#07BAB9",
        }
        # Keep the highest contribution level distinct from the text color.
        svg = svg.replace('rx="2" fill="#203B4E"', 'rx="2" fill="#83dcdb-high"')
        for old, new in palette.items():
            svg = svg.replace(old + '"', new + '"')
        svg = svg.replace('#83dcdb-high', '#83dcdb')
    return svg


if __name__ == '__main__':
    # Fetch once and render both variants before replacing either file.
    user = fetch_metrics()
    variants = {theme: render(user, theme) for theme in ("light", "dark")}
    for theme, svg in variants.items():
        (ROOT / "assets" / f"activity-{theme}.svg").write_text(svg, encoding="utf-8")
