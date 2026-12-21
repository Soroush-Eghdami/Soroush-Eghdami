#!/usr/bin/env python3
"""Draw Soroush's neofetch-style GitHub profile card.

Usage:
    python today.py                 # renders placeholders for live stats
    TOKEN=ghp_... python today.py   # renders live GitHub stats too

The script writes dark_mode.svg and light_mode.svg next to itself.
"""

from __future__ import annotations

import datetime as dt
import html
import io
import json
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

try:
    from PIL import Image, ImageOps
except ImportError as exc:  # pragma: no cover - friendly setup error
    raise SystemExit("Pillow is required. Run: pip install pillow") from exc


# --------------------------------------------------------------------------
# Personalization
# --------------------------------------------------------------------------

USERNAME = "Soroush-Eghdami"
DISPLAY_NAME = "Soroush Eghdami"

# Set your birthday to turn "Uptime" into your age, e.g. dt.date(2004, 5, 12).
# While it is None, Uptime counts from your GitHub account creation date.
BIRTHDAY: dt.date | None = None

# Rows shown in the card. Edit any of these to make it yours.
INFO: list[tuple[str, str]] = [
    ("OS", "Windows 11 · Linux"),
    ("Shell", "Bash · PowerShell"),
    ("Role", "Python Backend Developer"),
    ("Focus", "AI-powered RAG systems"),
    ("Stack", "Python · Django · DRF · FastAPI · Docker"),
    ("Data", "PostgreSQL · MongoDB · MySQL · Redis"),
    ("Study", "Computer Engineering · OS · Vision"),
    ("IDE", "VS Code"),
    ("Hobbies", "Coffee · Clean APIs · Side projects"),
]

THEMES: dict[str, dict[str, object]] = {
    "dark": {
        "bg": "#0d1117",
        "panel": "#161b22",
        "border": "#30363d",
        "text": "#e6edf3",
        "muted": "#8b949e",
        "accent": "#ffa657",
        "accent2": "#79c0ff",
        "art_start": "#ffd9a0",
        "art_end": "#ff8a5b",
        "glow": "#ff9e64",
        "glow_opacity": "0.16",
        "dot1": "#ff5f57",
        "dot2": "#febc2e",
        "dot3": "#28c840",
        "palette": [
            "#f7768e", "#ff9e64", "#e0af68", "#9ece6a",
            "#7aa2f7", "#bb9af7", "#7dcfff", "#c0caf5",
            "#ff5f7a", "#ffb86c", "#f4d35e", "#b9f27c",
            "#8ab4ff", "#d0a9ff", "#9be7ff", "#e6edf3",
        ],
    },
    "light": {
        "bg": "#ffffff",
        "panel": "#f6f8fa",
        "border": "#d0d7de",
        "text": "#1f2328",
        "muted": "#656d76",
        "accent": "#bc4c00",
        "accent2": "#0969da",
        "art_start": "#c2410c",
        "art_end": "#7c2d12",
        "glow": "#fb923c",
        "glow_opacity": "0.10",
        "dot1": "#ff5f57",
        "dot2": "#febc2e",
        "dot3": "#28c840",
        "palette": [
            "#cf222e", "#bc4c00", "#9a6700", "#116329",
            "#0969da", "#8250df", "#1b7c83", "#57606a",
            "#e5534b", "#fb8500", "#bf8700", "#2da44e",
            "#218bff", "#a475f9", "#3192aa", "#24292f",
        ],
    },
}

ASCII_COLS = 40
ASCII_ROWS = 25
ASCII_CUTOFF = 2
ASCII_RAMP = " .:-=+*#%@"
CARD_WIDTH = 900
CARD_HEIGHT = 568
INFO_WIDTH = 62

MONO_FONT = (
    "ui-monospace, 'SFMono-Regular', 'Cascadia Code', 'JetBrains Mono', "
    "Menlo, Consolas, 'Liberation Mono', monospace"
)
API_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": f"{USERNAME}-profile-card",
}

STAT_ROWS = [
    ("Repos", "repos"),
    ("Stars", "stars"),
    ("Followers", "followers"),
    ("Commits (yr)", "commits"),
    ("Lines of Code", "lines"),
]


# --------------------------------------------------------------------------
# Portrait -> ASCII art
# --------------------------------------------------------------------------

def load_portrait() -> tuple[Image.Image | None, str]:
    """Return (image, source label). photo.jpg wins over the GitHub avatar."""
    photo = Path(__file__).with_name("photo.jpg")
    if photo.exists():
        try:
            with Image.open(photo) as image:
                return image.convert("RGB"), "photo.jpg"
        except OSError as exc:
            print(f"Warning: could not read photo.jpg ({exc}); trying avatar.")
            return None, "initials"

    url = f"https://github.com/{USERNAME}.png?size=460"
    try:
        request = urllib.request.Request(url, headers=API_HEADERS)
        with urllib.request.urlopen(request, timeout=25) as response:
            data = response.read()
        with Image.open(io.BytesIO(data)) as image:
            return image.convert("RGB"), "GitHub avatar"
    except Exception as exc:  # network, HTTP, or Pillow error
        print(f"Warning: could not download avatar ({exc}); using initials.")
        return None, "initials"


def initials_art(cols: int = ASCII_COLS, rows: int = ASCII_ROWS) -> list[str]:
    """Fallback art with big 'SE' letters when the portrait can't be loaded."""
    font = {
        "S": [
            "#####",
            "#....",
            "#....",
            "####.",
            "....#",
            "....#",
            "#####",
        ],
        "E": [
            "#####",
            "#....",
            "#....",
            "####.",
            "#....",
            "#....",
            "#####",
        ],
    }
    scale = 2
    letter_w = len(font["S"][0]) * scale
    letter_h = len(font["S"]) * scale
    gap = 4 * scale
    total_w = letter_w * 2 + gap
    x0 = max(0, (cols - total_w) // 2)
    y0 = max(0, (rows - letter_h) // 2)

    grid = [[" "] * cols for _ in range(rows)]
    for index, letter in enumerate("SE"):
        pattern = font[letter]
        offset_x = x0 + index * (letter_w + gap)
        for py, line in enumerate(pattern):
            for px, cell in enumerate(line):
                if cell != "#":
                    continue
                for dy in range(scale):
                    for dx in range(scale):
                        gx = offset_x + px * scale + dx
                        gy = y0 + py * scale + dy
                        if 0 <= gx < cols and 0 <= gy < rows:
                            grid[gy][gx] = "#"
    return ["".join(line) for line in grid]


def ascii_art(
    image: Image.Image | None,
    cols: int = ASCII_COLS,
    rows: int = ASCII_ROWS,
    cutoff: int = ASCII_CUTOFF,
    ramp: str = ASCII_RAMP,
) -> list[str]:
    """Turn an image into fixed-size ASCII art (bright pixels -> dense chars)."""
    if image is None:
        return initials_art(cols, rows)

    gray = ImageOps.grayscale(image)
    gray = ImageOps.autocontrast(gray, cutoff=cutoff)
    gray = gray.resize((cols, rows), Image.Resampling.LANCZOS)
    pixels = gray.load()
    last = len(ramp) - 1

    lines: list[str] = []
    for y in range(rows):
        lines.append(
            "".join(ramp[min(last, pixels[x, y] * len(ramp) // 256)] for x in range(cols))
        )
    return lines


# --------------------------------------------------------------------------
# GitHub API
# --------------------------------------------------------------------------

def api_headers(token: str | None) -> dict[str, str]:
    headers = dict(API_HEADERS)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def api_json(
    url: str,
    token: str | None,
    *,
    data: bytes | None = None,
    attempts: int = 1,
    delay: float = 2.0,
):
    """GET/POST JSON from GitHub.

    Returns None for 202/204 responses. Retries server errors and 202s
    (GitHub computes some stats asynchronously and answers 202 first).
    """
    headers = api_headers(token)
    if data is not None:
        headers["Content-Type"] = "application/json"

    last_error: Exception | None = None
    for attempt in range(attempts):
        request = urllib.request.Request(
            url,
            data=data,
            headers=headers,
            method="POST" if data is not None else "GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                if response.status == 204:
                    return None
                if response.status == 202:
                    if attempt + 1 < attempts:
                        time.sleep(delay * (attempt + 1))
                        continue
                    return None
                body = response.read().decode("utf-8")
                return json.loads(body) if body.strip() else None
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code >= 500 and attempt + 1 < attempts:
                time.sleep(delay * (attempt + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(delay * (attempt + 1))
                continue
            raise
    if last_error is not None:
        raise last_error
    return None


def account_start(token: str | None) -> dt.date | None:
    """Fallback for BIRTHDAY: the day the GitHub account was created."""
    try:
        data = api_json(f"https://api.github.com/users/{USERNAME}", token)
        created = data.get("created_at") if isinstance(data, dict) else None
        if created:
            return dt.datetime.fromisoformat(created.replace("Z", "+00:00")).date()
    except Exception as exc:
        print(f"Warning: could not read GitHub account age ({exc}).")
    return None


def repo_lines(token: str, repo: str) -> int | None:
    """Lines added + deleted by USERNAME in one repo, or None if unavailable."""
    url = f"https://api.github.com/repos/{USERNAME}/{repo}/stats/contributors"
    try:
        data = api_json(url, token, attempts=4, delay=1.5)
    except Exception:
        return None

    if not isinstance(data, list):
        return None

    total = 0
    login = USERNAME.lower()
    for contributor in data:
        author = contributor.get("author") or {}
        if str(author.get("login", "")).lower() != login:
            continue
        for week in contributor.get("weeks", []):
            total += int(week.get("a", 0)) + int(week.get("d", 0))
    return total


def lines_changed(token: str, repos: list[str]) -> int | str:
    """Total lines changed across all owned repos (concurrently)."""
    if not token or not repos:
        return "..."

    total = 0
    checked = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(repo_lines, token, repo) for repo in repos]
        for future in as_completed(futures):
            value = future.result()
            if value is not None:
                total += value
                checked += 1
    return total if checked else "..."


def fetch_stats(token: str | None) -> dict[str, int | str]:
    """Repos, stars, followers and commits via GraphQL; lines via REST."""
    empty: dict[str, int | str] = {
        "repos": "...",
        "stars": "...",
        "followers": "...",
        "commits": "...",
        "lines": "...",
    }
    if not token:
        return empty

    query = """
    query($login: String!) {
      user(login: $login) {
        followers { totalCount }
        repositories(ownerAffiliations: OWNER, first: 100, isFork: false) {
          totalCount
          nodes { name stargazerCount }
        }
        contributionsCollection {
          totalCommitContributions
          restrictedContributionsCount
        }
      }
    }
    """
    payload = json.dumps({"query": query, "variables": {"login": USERNAME}}).encode("utf-8")

    try:
        data = api_json(
            "https://api.github.com/graphql",
            token,
            data=payload,
            attempts=2,
            delay=1.5,
        )
        if not isinstance(data, dict):
            raise ValueError("empty response")
        if data.get("errors"):
            first = data["errors"][0] if isinstance(data["errors"], list) else {}
            raise ValueError(first.get("message", "GraphQL error"))
        user = (data.get("data") or {}).get("user")
        if not user:
            raise ValueError("user not found")

        repositories = user.get("repositories") or {}
        nodes = repositories.get("nodes") or []
        contributions = user.get("contributionsCollection") or {}

        stats: dict[str, int | str] = {
            "repos": int(repositories.get("totalCount") or 0),
            "stars": sum(int(node.get("stargazerCount") or 0) for node in nodes),
            "followers": int((user.get("followers") or {}).get("totalCount") or 0),
            "commits": (
                int(contributions.get("totalCommitContributions") or 0)
                + int(contributions.get("restrictedContributionsCount") or 0)
            ),
        }
        repoNames = [str(node["name"]) for node in nodes if node.get("name")]
        stats["lines"] = lines_changed(token, repoNames)
        return stats
    except Exception as exc:
        print(f"Warning: GitHub stats failed ({exc}); showing placeholders.")
        return empty


# --------------------------------------------------------------------------
# Text helpers
# --------------------------------------------------------------------------

def row_parts(label: str, value: str, width: int = INFO_WIDTH) -> tuple[str, str, str]:
    label = str(label)
    value = str(value)
    dots = max(2, width - len(label) - len(value) - 2)
    return label, "." * dots, value


def row(label: str, value: str, width: int = INFO_WIDTH) -> str:
    """One dot-padded card row; every value ends in the same column."""
    label, dots, value = row_parts(label, value, width)
    return f"{label} {dots} {value}"


def years_months_days(start: dt.date, end: dt.date) -> tuple[int, int, int]:
    years = end.year - start.year
    months = end.month - start.month
    days = end.day - start.day
    if days < 0:
        months -= 1
        previous_month_end = end.replace(day=1) - dt.timedelta(days=1)
        days += previous_month_end.day
    if months < 0:
        years -= 1
        months += 12
    return max(0, years), max(0, months), max(0, days)


def uptime(start: dt.date | None) -> str:
    if start is None:
        return "..."
    today = dt.date.today()
    if start > today:
        return "just now"
    years, months, days = years_months_days(start, today)
    parts: list[str] = []
    if years:
        parts.append(f"{years} year{'s' if years != 1 else ''}")
    if months:
        parts.append(f"{months} month{'s' if months != 1 else ''}")
    parts.append(f"{days} day{'s' if days != 1 else ''}")
    return ", ".join(parts)


def fmt_int(value: int | str) -> str:
    return f"{value:,}" if isinstance(value, int) else str(value)


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


# --------------------------------------------------------------------------
# SVG
# --------------------------------------------------------------------------

def svg_row(
    label: str,
    value: str,
    width: int,
    x: int,
    y: float,
    theme: dict[str, object],
    label_color: str,
    value_weight: int = 600,
) -> str:
    label, dots, value = row_parts(label, value, width)
    return (
        f'<text x="{x}" y="{y:.1f}" class="mono" font-size="13" xml:space="preserve">'
        f'<tspan fill="{label_color}" font-weight="700">{esc(label)}</tspan>'
        f'<tspan fill="{theme["muted"]}" font-weight="400"> {esc(dots)} </tspan>'
        f'<tspan fill="{theme["text"]}" font-weight="{value_weight}">{esc(value)}</tspan>'
        f"</text>"
    )


def render_svg(
    theme_name: str,
    art_lines: list[str],
    info_rows: list[tuple[str, str]],
    stat_rows: list[tuple[str, str]],
    portrait_source: str,
) -> str:
    theme = THEMES[theme_name]
    width, height = CARD_WIDTH, CARD_HEIGHT
    x_art = 38
    x_info = 372
    parts: list[str] = []

    parts.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" '
        f'aria-labelledby="card-title card-desc">'
    )
    parts.append(f'<title id="card-title">{esc(DISPLAY_NAME)} — developer profile card</title>')
    parts.append(
        '<desc id="card-desc">Neofetch-style profile card with an ASCII portrait, '
        "tech stack, current focus and live GitHub statistics.</desc>"
    )
    parts.append(
        "<style>"
        f".mono {{ font-family: {MONO_FONT}; white-space: pre; }}"
        "</style>"
    )
    parts.append(
        "<defs>"
        f'<clipPath id="card-clip"><rect x="0" y="0" width="{width}" height="{height}" rx="18"/></clipPath>'
        '<linearGradient id="art-grad" gradientUnits="userSpaceOnUse" '
        f'x1="{x_art}" y1="108" x2="{x_art + 288}" y2="504">'
        f'<stop offset="0" stop-color="{theme["art_start"]}"/>'
        f'<stop offset="1" stop-color="{theme["art_end"]}"/>'
        "</linearGradient>"
        '<radialGradient id="art-glow" cx="50%" cy="50%" r="50%">'
        f'<stop offset="0" stop-color="{theme["glow"]}" stop-opacity="{theme["glow_opacity"]}"/>'
        f'<stop offset="1" stop-color="{theme["glow"]}" stop-opacity="0"/>'
        "</radialGradient>"
        "</defs>"
    )

    # Card body
    parts.append('<g clip-path="url(#card-clip)">')
    parts.append(f'<rect width="{width}" height="{height}" fill="{theme["bg"]}"/>')
    parts.append('<ellipse cx="185" cy="300" rx="205" ry="235" fill="url(#art-glow)"/>')

    # Title bar
    parts.append(f'<rect width="{width}" height="38" fill="{theme["panel"]}"/>')
    parts.append(f'<line x1="0" y1="38" x2="{width}" y2="38" stroke="{theme["border"]}" stroke-width="1"/>')
    for cx, key in ((22, "dot1"), (41, "dot2"), (60, "dot3")):
        parts.append(f'<circle cx="{cx}" cy="19" r="5.2" fill="{theme[key]}"/>')
    parts.append(
        f'<text x="{width // 2}" y="23.5" text-anchor="middle" class="mono" '
        f'font-size="12" fill="{theme["muted"]}">soroush@github: ~/profile</text>'
    )

    # Main header
    parts.append(
        f'<text x="{x_art}" y="74" class="mono" font-size="21" font-weight="700">'
        f'<tspan fill="{theme["accent"]}">soroush</tspan>'
        f'<tspan fill="{theme["muted"]}">@</tspan>'
        f'<tspan fill="{theme["accent2"]}">github</tspan>'
        "</text>"
    )
    parts.append(
        f'<text x="{width - 38}" y="73" text-anchor="end" class="mono" '
        f'font-size="11.5" fill="{theme["muted"]}">auto-updated daily</text>'
    )
    parts.append(f'<line x1="38" y1="90" x2="{width - 38}" y2="90" stroke="{theme["border"]}" stroke-width="1"/>')

    # ASCII portrait
    art_y = 122.0
    art_line_height = 15.5
    for index, line in enumerate(art_lines):
        y = art_y + index * art_line_height
        parts.append(
            f'<text x="{x_art}" y="{y:.1f}" class="mono" font-size="12" font-weight="500" '
            f'fill="url(#art-grad)" xml:space="preserve">{esc(line)}</text>'
        )
    parts.append(
        f'<text x="{x_art}" y="526" class="mono" font-size="11" fill="{theme["muted"]}">'
        f"# ASCII portrait · {esc(portrait_source)}</text>"
    )

    # Profile rows
    info_y = 122.0
    info_line_height = 22.4
    for index, (label, value) in enumerate(info_rows):
        parts.append(
            svg_row(
                label,
                value,
                INFO_WIDTH,
                x_info,
                info_y + index * info_line_height,
                theme,
                str(theme["accent"]),
            )
        )

    # GitHub stats section
    parts.append(
        f'<text x="{x_info}" y="364" class="mono" font-size="12" font-weight="700" '
        f'letter-spacing="1.2" fill="{theme["accent2"]}">GITHUB STATS</text>'
    )
    parts.append(
        f'<line x1="486" y1="360" x2="{width - 38}" y2="360" '
        f'stroke="{theme["border"]}" stroke-width="1"/>'
    )
    stats_y = 390.0
    stats_line_height = 23.0
    for index, (label, value) in enumerate(stat_rows):
        parts.append(
            svg_row(
                label,
                value,
                INFO_WIDTH,
                x_info,
                stats_y + index * stats_line_height,
                theme,
                str(theme["accent2"]),
            )
        )

    # Neofetch-style color palette
    palette_y = 508
    block_w, block_h, gap = 55, 9, 6
    palette = theme["palette"]
    assert isinstance(palette, list)
    for index, color in enumerate(palette):
        block_row, block_col = divmod(index, 8)
        x = x_info + block_col * (block_w + gap)
        y = palette_y + block_row * (block_h + gap)
        parts.append(
            f'<rect x="{x}" y="{y}" width="{block_w}" height="{block_h}" rx="2.5" fill="{color}"/>'
        )

    parts.append("</g>")
    parts.append(
        f'<rect x="0.75" y="0.75" width="{width - 1.5}" height="{height - 1.5}" rx="18" '
        f'fill="none" stroke="{theme["border"]}" stroke-width="1.5"/>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main() -> None:
    token = (
        os.environ.get("TOKEN")
        or os.environ.get("STATS_TOKEN")
        or os.environ.get("GITHUB_TOKEN")
        or ""
    ).strip()

    portrait, portrait_source = load_portrait()
    art_lines = ascii_art(portrait)

    if BIRTHDAY is not None:
        start = BIRTHDAY
    else:
        start = account_start(token or None)

    info_rows = list(INFO)
    info_rows.insert(2, ("Uptime", uptime(start)))

    stats = fetch_stats(token or None)
    stat_rows = [(label, fmt_int(stats[key])) for label, key in STAT_ROWS]

    base = Path(__file__).resolve().parent
    for theme_name in THEMES:
        svg = render_svg(theme_name, art_lines, info_rows, stat_rows, portrait_source)
        output = base / f"{theme_name}_mode.svg"
        output.write_text(svg, encoding="utf-8")
        print(f"Wrote {output.name}")

    if not token:
        print("No TOKEN set: stats are shown as '...' (the Action fills them in).")


if __name__ == "__main__":
    main()
