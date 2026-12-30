import argparse
import base64
import html
import json
import os
import shutil
import sys
import textwrap
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

API_BASE = "https://api.github.com"
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent.parent / "assets" / "contributions"
DEFAULT_LOGO_DIR = DEFAULT_OUTPUT_DIR / "logos"
FONT_FAMILY = "Segoe UI, Helvetica, Arial, sans-serif"

CARD_WIDTH = 360
CARD_HEIGHT = 236

TECH_FONT_SIZE = 10
TECH_PILL_Y = 76
TECH_PILL_HEIGHT = 21
TECH_PILL_GAP = 5
TECH_COLORS = {
    "Java": "#F89820",
    "TypeScript": "#58A6FF",
    "React": "#61DAFB",
    "Kotlin": "#BC8CFF",
}

STAT_FONT_SIZE = 11.5
PR_FONT_SIZE = 11.8
STAR_COLOR = "#E3B341"
STAR_TEXT_COLOR = "#F4D58D"
FORK_COLOR = "#39C5CF"
FORK_TEXT_COLOR = "#A5E8ED"

COLORS = {
    "outer_background": "#0D1117",
    "card_background": "#0F1418",
    "border": "#30363D",
    "title": "#F0F6FC",
    "description": "#9DA7B3",
    "secondary": "#8B949E",
    "java": "#F89820",
}

CARDS = [
    {
        "filename": "kestra.svg",
        "repo": "kestra-io/kestra",
        "title": "Kestra",
        "accent": "#58A6FF",
        "merged_prs": 2,
        "technologies": ["Java"],
        "prs": [
            {
                "label": "#21741",
                "url": "https://github.com/kestra-io/kestra/pull/21741",
                "aria": "Kestra pull request 21741",
            },
            {
                "label": "#423",
                "url": "https://github.com/kestra-io/plugin-serdes/pull/423",
                "aria": "Kestra Plugin Serdes pull request 423",
            },
        ],
        "description": "Reliability fixes, shutdown handling and Avro serialization improvements.",
        "footnote": "Kestra + Plugin Serdes",
        "logo": "kestra.png",
    },
    {
        "filename": "axelix.svg",
        "repo": "axelixlabs/axelix",
        "title": "Axelix",
        "accent": "#BC8CFF",
        "merged_prs": 2,
        "technologies": ["Java", "TypeScript", "Kotlin"],
        "prs": [
            {
                "label": "#2229",
                "url": "https://github.com/axelixlabs/axelix/pull/2229",
                "aria": "Axelix pull request 2229",
            },
            {
                "label": "#2268",
                "url": "https://github.com/axelixlabs/axelix/pull/2268",
                "aria": "Axelix pull request 2268",
            },
        ],
        "description": "OpenAPI-driven model generation, schema verification and version-handling fixes.",
        "logo": "axelix.png",
    },
    {
        "filename": "streamshub.svg",
        "repo": "streamshub/console",
        "title": "Streamshub Console",
        "accent": "#39C5CF",
        "merged_prs": 4,
        "technologies": ["Java", "TypeScript", "React"],
        "prs": [
            {
                "label": "#3158",
                "url": "https://github.com/streamshub/console/pull/3158",
                "aria": "Streamshub Console pull request 3158",
            },
            {
                "label": "#3193",
                "url": "https://github.com/streamshub/console/pull/3193",
                "aria": "Streamshub Console pull request 3193",
            },
            {
                "label": "#3118",
                "url": "https://github.com/streamshub/console/pull/3118",
                "aria": "Streamshub Console pull request 3118",
            },
            {
                "label": "#3119",
                "url": "https://github.com/streamshub/console/pull/3119",
                "aria": "Streamshub Console pull request 3119",
            },
        ],
        "description": "Kafka console improvements, configuration UX and reliable event-stream testing.",
        "logo": "streamshub.png",
    },
]


class GitHubAPIError(RuntimeError):
    pass


def escape_xml(value):
    return html.escape(str(value), quote=True)


def estimate_text_width(value, font_size):
    return len(str(value)) * font_size * 0.6


def load_logo_data_uri(filename):
    logo_path = DEFAULT_LOGO_DIR / filename
    if not logo_path.is_file():
        raise FileNotFoundError(f"Logo asset not found: {logo_path}")
    data = logo_path.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"Logo asset is not a valid PNG: {logo_path}")
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def fetch_repo_metadata(repo, token=None, timeout=20):
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "soubhagya-behera-contribution-cards",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    request = urllib.request.Request(f"{API_BASE}/repos/{repo}", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        message = f"GitHub API request for {repo} failed with HTTP {exc.code}"
        if exc.code in (403, 429):
            remaining = exc.headers.get("X-RateLimit-Remaining")
            reset = exc.headers.get("X-RateLimit-Reset")
            if remaining == "0":
                message += " because the API rate limit was exceeded"
                if reset and reset.isdigit():
                    reset_time = datetime.fromtimestamp(
                        int(reset), tz=timezone.utc
                    ).strftime("%Y-%m-%d %H:%M:%S UTC")
                    message += f" (resets at {reset_time})"
                if not token:
                    message += "; set GITHUB_TOKEN to authenticate requests"
            else:
                message += f": {exc.reason}"
        else:
            message += f": {exc.reason}"
        raise GitHubAPIError(message) from exc
    except urllib.error.URLError as exc:
        raise GitHubAPIError(f"Network error while fetching {repo}: {exc.reason}") from exc
    except TimeoutError as exc:
        raise GitHubAPIError(f"Timed out while fetching {repo}") from exc

    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GitHubAPIError(f"Invalid JSON returned for {repo}") from exc

    if not isinstance(payload, dict):
        raise GitHubAPIError(f"Unexpected response type for {repo}")

    required = ("full_name", "stargazers_count", "forks_count", "language")
    missing = [field for field in required if field not in payload]
    if missing:
        raise GitHubAPIError(f"Missing required fields for {repo}: {', '.join(missing)}")

    full_name = payload["full_name"]
    if not isinstance(full_name, str) or not full_name.strip():
        raise GitHubAPIError(f"Invalid full_name returned for {repo}")

    for field in ("stargazers_count", "forks_count"):
        value = payload[field]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise GitHubAPIError(f"Invalid {field} returned for {repo}")

    language = payload["language"]
    if language is None:
        language = "Not detected"
    elif not isinstance(language, str) or not language.strip():
        raise GitHubAPIError(f"Invalid or missing language returned for {repo}")
    else:
        language = language.strip()

    return {
        "full_name": full_name.strip(),
        "stargazers_count": payload["stargazers_count"],
        "forks_count": payload["forks_count"],
        "language": language,
    }


def render_tech_pills(technologies):
    parts = []
    x = 20.0
    for tech in technologies:
        label = escape_xml(tech)
        width = round(17.5 + estimate_text_width(tech, TECH_FONT_SIZE) + 8.5, 1)
        dot_color = TECH_COLORS.get(tech, COLORS["secondary"])
        parts.append(
            f'  <rect x="{x:.1f}" y="{TECH_PILL_Y}" width="{width:.1f}" height="{TECH_PILL_HEIGHT}" rx="10.5" fill="{COLORS["outer_background"]}" stroke="{COLORS["border"]}" stroke-width="1"/>\n'
            f'  <circle cx="{x + 10.5:.1f}" cy="{TECH_PILL_Y + 10.5}" r="2.8" fill="{dot_color}"/>\n'
            f'  <text x="{x + 17.5:.1f}" y="{TECH_PILL_Y + 14.2:.1f}" font-family="{FONT_FAMILY}" font-size="{TECH_FONT_SIZE}" font-weight="600" fill="{COLORS["title"]}">{label}</text>'
        )
        x += width + TECH_PILL_GAP
    return "\n".join(parts), x - TECH_PILL_GAP


def render_stats(metadata):
    stars_text = escape_xml(f"{metadata['stargazers_count']:,}")
    forks_text = escape_xml(f"{metadata['forks_count']:,}")
    right_edge = CARD_WIDTH - 20

    star_text_width = estimate_text_width(f"{metadata['stargazers_count']:,}", STAT_FONT_SIZE)
    fork_text_width = estimate_text_width(f"{metadata['forks_count']:,}", STAT_FONT_SIZE)

    fork_text_x = right_edge
    fork_text_left = right_edge - fork_text_width
    fork_icon_left = fork_text_left - 5 - 13
    star_text_x = fork_icon_left - 14 - star_text_width
    star_icon_left = star_text_x - 5 - 14
    star_cx = star_icon_left + 7
    fork_cx = fork_icon_left + 7.25

    svg = (
        f'  <circle cx="{star_cx:.1f}" cy="86.5" r="12.5" fill="url(#starGlow)"/>\n'
        f'  <path d="M 0 -7 L 1.8 -2.4 L 6.7 -2.2 L 2.9 0.9 L 4.1 5.7 L 0 3 L -4.1 5.7 L -2.9 0.9 L -6.7 -2.2 L -1.8 -2.4 Z" transform="translate({star_cx:.1f} 86.5)" fill="{STAR_COLOR}"/>\n'
        f'  <text x="{star_text_x:.1f}" y="90.6" font-family="{FONT_FAMILY}" font-size="{STAT_FONT_SIZE}" font-weight="600" fill="{STAR_TEXT_COLOR}">{stars_text}</text>\n'
        f'  <circle cx="{fork_cx:.1f}" cy="86.5" r="12.5" fill="url(#forkGlow)"/>\n'
        f'  <g transform="translate({fork_icon_left:.1f} 78.5)" fill="none" stroke="{FORK_COLOR}" stroke-width="1.7" stroke-linecap="round">\n'
        f'    <circle cx="3.5" cy="3" r="2" fill="{FORK_COLOR}" stroke="none"/>\n'
        f'    <circle cx="3.5" cy="13" r="2" fill="{FORK_COLOR}" stroke="none"/>\n'
        f'    <circle cx="11" cy="8" r="2" fill="{FORK_COLOR}" stroke="none"/>\n'
        f'    <line x1="3.5" y1="5" x2="3.5" y2="11"/>\n'
        f'    <line x1="3.5" y1="6.2" x2="9.2" y2="8"/>\n'
        f'  </g>\n'
        f'  <text x="{fork_text_x:.1f}" y="90.6" text-anchor="end" font-family="{FONT_FAMILY}" font-size="{STAT_FONT_SIZE}" font-weight="600" fill="{FORK_TEXT_COLOR}">{forks_text}</text>'
    )
    return svg, star_icon_left


def render_pr_links(card):
    right_edge = CARD_WIDTH - 20
    labels = [pr["label"] for pr in card["prs"]]
    separator_gap = 13
    total_width = sum(estimate_text_width(label, PR_FONT_SIZE) for label in labels)
    total_width += separator_gap * (len(labels) - 1)
    x = right_edge - total_width

    parts = []
    for index, pr in enumerate(card["prs"]):
        label = escape_xml(pr["label"])
        url = escape_xml(pr["url"])
        aria = escape_xml(pr["aria"])
        parts.append(
            f'  <a href="{url}" xlink:href="{url}" target="_blank" aria-label="{aria}">'
            f'<text x="{x:.1f}" y="142" font-family="{FONT_FAMILY}" font-size="{PR_FONT_SIZE}" font-weight="600" fill="{card["accent"]}" text-decoration="underline">{label}</text></a>'
        )
        x += estimate_text_width(pr["label"], PR_FONT_SIZE)
        if index < len(labels) - 1:
            parts.append(
                f'  <text x="{x + 5:.1f}" y="142" font-family="{FONT_FAMILY}" font-size="11.5" fill="{COLORS["secondary"]}">·</text>'
            )
            x += separator_gap
    return "\n".join(parts)


def render_card(card, metadata):
    title = escape_xml(card["title"])
    merged = int(card["merged_prs"])
    merged_text = escape_xml(merged)
    stars_text = escape_xml(f"{metadata['stargazers_count']:,}")
    forks_text = escape_xml(f"{metadata['forks_count']:,}")

    lines = textwrap.wrap(
        card["description"],
        width=50,
        break_long_words=False,
        break_on_hyphens=False,
    )
    if not lines or len(lines) > 2:
        raise ValueError(f"Description for {card['title']} must fit in two lines")

    logo_uri = load_logo_data_uri(card["logo"])
    logo_label = escape_xml(f"{card['title']} logo")
    tech_svg, tech_end = render_tech_pills(card["technologies"])
    stats_svg, star_left = render_stats(metadata)
    if star_left < tech_end + 8:
        raise ValueError(f"Technology pills overlap stars/forks on {card['title']} card")
    links_svg = render_pr_links(card)

    description_svg = "\n".join(
        f'  <text x="20" y="{174 + index * 15}" font-family="{FONT_FAMILY}" '
        f'font-size="11.4" fill="{COLORS["description"]}">{escape_xml(line)}</text>'
        for index, line in enumerate(lines)
    )

    footnote = card.get("footnote")
    footnote_svg = (
        f'\n  <text x="20" y="214" font-family="{FONT_FAMILY}" font-size="9.8" '
        f'fill="{COLORS["secondary"]}">{escape_xml(footnote)}</text>'
        if footnote
        else ""
    )

    count_label_x = 20 + estimate_text_width(merged, 32) + 8
    pr_text = ", ".join(pr["label"] for pr in card["prs"])
    tech_text = ", ".join(card["technologies"])
    accessible_description = escape_xml(
        f"{metadata['full_name']} — {merged} merged PRs ({pr_text}); "
        f"contribution technologies: {tech_text}; "
        f"{metadata['stargazers_count']:,} stars and {metadata['forks_count']:,} forks."
    )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{CARD_WIDTH}" height="{CARD_HEIGHT}" viewBox="0 0 {CARD_WIDTH} {CARD_HEIGHT}" role="img" aria-labelledby="title desc">
  <title id="title">{title} — {merged_text} merged PRs</title>
  <desc id="desc">{accessible_description}</desc>
  <defs>
    <clipPath id="logoClip"><circle cx="39" cy="49" r="19"/></clipPath>
    <radialGradient id="starGlow">
      <stop offset="0" stop-color="{STAR_COLOR}" stop-opacity="0.28"/>
      <stop offset="0.55" stop-color="{STAR_COLOR}" stop-opacity="0.10"/>
      <stop offset="1" stop-color="{STAR_COLOR}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="forkGlow">
      <stop offset="0" stop-color="{FORK_COLOR}" stop-opacity="0.26"/>
      <stop offset="0.55" stop-color="{FORK_COLOR}" stop-opacity="0.09"/>
      <stop offset="1" stop-color="{FORK_COLOR}" stop-opacity="0"/>
    </radialGradient>
  </defs>
  <rect width="{CARD_WIDTH}" height="{CARD_HEIGHT}" rx="14" fill="{COLORS['outer_background']}"/>
  <rect x="3" y="3" width="{CARD_WIDTH - 6}" height="{CARD_HEIGHT - 6}" rx="11" fill="{COLORS['card_background']}" stroke="{COLORS['border']}" stroke-width="1"/>
  <rect x="20" y="16" width="36" height="3" rx="1.5" fill="{card['accent']}"/>
  <circle cx="39" cy="49" r="19.5" fill="{COLORS['outer_background']}" stroke="{COLORS['border']}" stroke-width="1"/>
  <g clip-path="url(#logoClip)" role="img" aria-label="{logo_label}">
    <title>{logo_label}</title>
    <image x="20" y="30" width="38" height="38" preserveAspectRatio="xMidYMid meet" href="{logo_uri}"/>
  </g>
  <text x="68" y="56" font-family="{FONT_FAMILY}" font-size="23" font-weight="700" fill="{COLORS['title']}">{title}</text>
{tech_svg}
{stats_svg}
  <line x1="20" y1="109" x2="340" y2="109" stroke="{COLORS['border']}" stroke-width="1"/>
  <text x="20" y="146" font-family="{FONT_FAMILY}" font-size="32" font-weight="700" fill="{COLORS['title']}">{merged_text}</text>
  <text x="{count_label_x:.1f}" y="142" font-family="{FONT_FAMILY}" font-size="9.8" font-weight="700" letter-spacing="1" fill="{COLORS['description']}">MERGED PRs</text>
{links_svg}
{description_svg}{footnote_svg}
</svg>
"""


def write_cards(rendered):
    pending = []
    for path, content in rendered:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.read_text(encoding="utf-8") == content:
            continue
        pending.append(
            {
                "path": path,
                "temp": path.with_name(path.name + ".tmp"),
                "backup": path.with_name(path.name + ".bak"),
                "content": content,
            }
        )

    if not pending:
        return []

    written = []
    replaced = []
    try:
        for entry in pending:
            entry["temp"].write_text(entry["content"], encoding="utf-8", newline="\n")
            entry["existed"] = entry["path"].exists()
        for entry in pending:
            if entry["existed"]:
                shutil.copy2(entry["path"], entry["backup"])
        for entry in pending:
            os.replace(entry["temp"], entry["path"])
            written.append(entry["path"])
            replaced.append(entry)
    except OSError as exc:
        rollback_errors = []
        for entry in reversed(replaced):
            try:
                if entry["existed"]:
                    if entry["backup"].exists():
                        os.replace(entry["backup"], entry["path"])
                elif entry["path"].exists():
                    entry["path"].unlink()
            except OSError as rollback_exc:
                rollback_errors.append(rollback_exc)
        for entry in pending:
            for artifact in ("temp", "backup"):
                artifact_path = entry[artifact]
                try:
                    if artifact_path.exists():
                        artifact_path.unlink()
                except OSError as cleanup_exc:
                    rollback_errors.append(cleanup_exc)
        if rollback_errors:
            raise OSError(
                f"card update failed ({exc}); rollback/cleanup also failed: "
                + "; ".join(str(error) for error in rollback_errors)
            ) from exc
        raise

    for entry in pending:
        try:
            if entry["backup"].exists():
                entry["backup"].unlink()
        except OSError:
            pass
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate OSS contribution SVG cards.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory where the SVG cards are written.",
    )
    args = parser.parse_args(argv)

    token = os.environ.get("GITHUB_TOKEN", "").strip() or None

    try:
        metadata = {
            card["repo"]: fetch_repo_metadata(card["repo"], token=token) for card in CARDS
        }
        rendered = []
        for card in CARDS:
            content = render_card(card, metadata[card["repo"]])
            ET.fromstring(content)
            rendered.append((args.output_dir / card["filename"], content))
        written = write_cards(rendered)
    except (GitHubAPIError, ValueError, OSError, ET.ParseError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if written:
        print("Updated: " + ", ".join(str(path) for path in written))
    else:
        print("Contribution cards are already up to date.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
