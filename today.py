#!/usr/bin/env python3
"""Build Soroush's profile graphics.

Outputs:
    dark_mode.svg / light_mode.svg       neofetch-style profile card
    link_<name>_<theme>.svg              pixel link buttons
    pacman_<theme>.svg                   animated contribution calendar

A fixed, coloured bonsai ASCII artwork from assets/ascii/ is used on the card.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ASCII_DIR = ROOT / "assets" / "ascii"

# ---------------------------------------------------------------------------
# Personalization
# ---------------------------------------------------------------------------

USERNAME = "Soroush-Eghdami"
DISPLAY_NAME = "Soroush Eghdami"
TITLE = "soroush@eghdami"

# Set your birthday to show your age as Uptime, e.g. dt.date(2004, 5, 12).
# While it is None, Uptime counts from your GitHub account creation date.
BIRTHDAY: dt.date | None = None

INFO = [
    ("OS", "Windows 11, Linux"),
    ("Uptime", None),
    ("Host", "404: Location Not Found"),
    ("Kernel", "Python Backend Developer"),
    ("IDE", "VS Code, PyCharm"),
    None,
    ("Languages.Programming", "Python, JavaScript, SQL, Bash"),
    ("Languages.Computer", "HTML, CSS, REST, Docker"),
    ("Languages.Real", "Persian, English"),
    None,
    ("Focus.AI", "RAG Systems, LLM Apps, Retrieval"),
    ("Focus.Web", "Django, DRF, FastAPI, PostgreSQL"),
    ("Hobbies", "Coffee, Clean APIs, Side Projects"),
]

CONTACT = [
    ("Email", "Soroush.egh@gmail.com"),
    ("Telegram", "@inairplanemode"),
    ("GitHub", "Soroush-Eghdami"),
]

LINK_URLS = {
    "github": "https://github.com/Soroush-Eghdami",
    "telegram": "https://t.me/inairplanemode",
    "email": "mailto:Soroush.egh@gmail.com",
}

# ---------------------------------------------------------------------------
# Design tokens (kept in sync with the card palette)
# ---------------------------------------------------------------------------

ADVANCE = 0.5995

MARGIN = 15
GUTTER = 18
CANVAS_W = 1018
ART_COL_WIDTH = 414.0
ART_CELL_ASPECT = 0.54

PANEL_FONT = 16.0
PANEL_LINE = 20.0
PANEL_COLS = 58

# Consolas advances about 0.55em per glyph; the generic monospace fallback
# advances 0.60em. The @font-face re-declares Consolas at size-adjust:109%, so
# both paths land on 0.55 * 1.09 = 0.5995 and the layout never depends on the
# viewer having Consolas installed.
THEMES = {
    "dark": {
        "bg": "#161b22", "fg": "#c9d1d9", "art": "#c9d1d9",
        "key": "#F76E0A", "value": "#a5d6ff",
        "add": "#3fb950", "del": "#f85149", "dots": "#616e7f",
        "art_leaf_d": "#238636", "art_leaf_m": "#3fb950", "art_leaf_l": "#56d364",
        "art_trunk_d": "#9e6a03", "art_trunk_m": "#bb8009", "art_trunk_l": "#e3b341",
        "art_pot_d": "#1f6feb", "art_pot_m": "#388bfd", "art_pot_l": "#79c0ff",
        "art_sun": "#f85149",
    },
    "light": {
        "bg": "#ffffff", "fg": "#24292f", "art": "#24292f",
        "key": "#bc4c00", "value": "#0550ae",
        "add": "#1a7f37", "del": "#cf222e", "dots": "#8c959f",
        "art_leaf_d": "#116329", "art_leaf_m": "#1a7f37", "art_leaf_l": "#2da44e",
        "art_trunk_d": "#4d2d00", "art_trunk_m": "#7d4e00", "art_trunk_l": "#9a6700",
        "art_pot_d": "#0550ae", "art_pot_m": "#0969da", "art_pot_l": "#54aeff",
        "art_sun": "#cf222e",
    },
}

CLAUDE_CORAL = {"dark": "#D97757", "light": "#C15F3C"}

LINE_MID = 0.35
LINE_PAD = 0.65

API_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": f"{USERNAME}-profile-card",
}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def esc(text: object) -> str:
    return html.escape(str(text), quote=False)


def mix(a: str, b: str, t: float) -> str:
    """Blend two #rrggbb colours: t=0 is a, t=1 is b."""
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ca, cb))


def parse_dt(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def fmt_stats(raw: dict[str, int | None]) -> dict[str, str]:
    keys = ("repos", "contrib", "stars", "commits", "followers", "loc", "added", "deleted")
    return {k: f"{raw[k]:,}" if isinstance(raw.get(k), int) else "--" for k in keys}


def uptime(start: dt.date | None, today: dt.date | None = None) -> str:
    if start is None:
        return "--"
    today = today or dt.date.today()
    if start > today:
        return "just now"
    years = today.year - start.year
    months = today.month - start.month
    days = today.day - start.day
    if days < 0:
        months -= 1
        prev = today.replace(day=1) - dt.timedelta(days=1)
        days += prev.day
    if months < 0:
        years -= 1
        months += 12

    def plural(n: int, word: str) -> str:
        return f"{n} {word}" + ("" if n == 1 else "s")

    return f"{plural(max(0, years), 'year')}, {plural(max(0, months), 'month')}, {plural(max(0, days), 'day')}"


# ---------------------------------------------------------------------------
# GitHub API
# ---------------------------------------------------------------------------

def api_headers(token: str | None) -> dict[str, str]:
    headers = dict(API_HEADERS)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def api_json(url: str, token: str | None, *, data: bytes | None = None,
             attempts: int = 1, delay: float = 1.5):
    headers = api_headers(token)
    if data is not None:
        headers["Content-Type"] = "application/json"
    last_error: Exception | None = None
    for attempt in range(attempts):
        request = urllib.request.Request(
            url, data=data, headers=headers,
            method="POST" if data is not None else "GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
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
    if last_error:
        raise last_error
    return None


def graphql(token: str, query: str, variables: dict) -> dict:
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    data = api_json("https://api.github.com/graphql", token, data=payload, attempts=2, delay=1.5)
    if not isinstance(data, dict):
        raise ValueError("empty GraphQL response")
    if data.get("errors"):
        first = data["errors"][0] if isinstance(data["errors"], list) else {}
        raise ValueError(first.get("message", "GraphQL error"))
    return data["data"]


MAIN_QUERY = """
query($login: String!) {
  user(login: $login) {
    createdAt
    followers { totalCount }
    repositories(ownerAffiliations: OWNER, first: 100, isFork: false) {
      totalCount
      nodes { name stargazerCount }
    }
    repositoriesContributedTo(first: 1, contributionTypes: [COMMIT, PULL_REQUEST, REPOSITORY]) {
      totalCount
    }
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date weekday contributionCount contributionLevel
          }
        }
      }
    }
  }
}
"""

COMMITS_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      restrictedContributionsCount
    }
  }
}
"""

LEVELS = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2,
          "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}


def normalize_calendar(cal: dict) -> dict:
    weeks = []
    for week in cal.get("weeks", []):
        slots: list[dict | None] = [None] * 7
        for day in week.get("contributionDays", []):
            slots[int(day["weekday"])] = {
                "date": day["date"],
                "count": int(day["contributionCount"]),
                "level": LEVELS.get(day["contributionLevel"], 0),
            }
        weeks.append(slots)
    return {"total": int(cal.get("totalContributions") or 0), "weeks": weeks}


def attr_dict(attrs: str) -> dict[str, str]:
    return {m.group(1): html.unescape(m.group(2))
            for m in re.finditer(r'([\w:-]+)\s*=\s*"([^"]*)"', attrs)}


def fetch_public_calendar() -> dict | None:
    """Scrape GitHub's public calendar HTML (fallback when there is no token)."""
    try:
        url = f"https://github.com/users/{USERNAME}/contributions"
        request = urllib.request.Request(url, headers={
            "Accept": "text/html", "User-Agent": API_HEADERS["User-Agent"],
        })
        with urllib.request.urlopen(request, timeout=30) as response:
            page = response.read().decode("utf-8", errors="replace")

        counts: dict[str, int] = {}
        for match in re.finditer(r"<tool-tip\b([^>]*)>(.*?)</tool-tip>", page, re.S):
            attrs = attr_dict(match.group(1))
            target = attrs.get("for")
            if not target:
                continue
            text = re.sub(r"<[^>]+>", "", match.group(2))
            found = re.search(r"(\d[\d,]*)\s+contribution", text)
            counts[target] = int(found.group(1).replace(",", "")) if found else 0

        grid: dict[int, dict[int, dict]] = {}
        max_col = -1
        for match in re.finditer(r"<td\b([^>]*)>", page):
            attrs = attr_dict(match.group(1))
            if "data-date" not in attrs:
                continue
            day_id = attrs.get("id", "")
            found = re.search(r"component-(\d+)-(\d+)", day_id)
            if found:
                row, col = int(found.group(1)), int(found.group(2))
            else:
                day_date = dt.date.fromisoformat(attrs["data-date"])
                row = (day_date.weekday() + 1) % 7
                col = 0
            max_col = max(max_col, col)
            grid.setdefault(col, {})[row] = {
                "date": attrs["data-date"],
                "count": counts.get(day_id, 0),
                "level": int(attrs.get("data-level", 0)),
            }

        if max_col < 0:
            return None
        weeks = []
        for col in range(max_col + 1):
            slots: list[dict | None] = [None] * 7
            for row, day in grid.get(col, {}).items():
                slots[row] = day
            weeks.append(slots)
        total = sum(day["count"] for week in weeks for day in week if day)
        return {"total": total, "weeks": weeks}
    except Exception as exc:
        print(f"Warning: could not fetch public calendar ({exc}).")
        return None


def placeholder_calendar() -> dict:
    """A 53-week empty grid so the board can still render offline."""
    today = dt.date.today()
    start = today - dt.timedelta(days=364)
    start -= dt.timedelta(days=(start.weekday() + 1) % 7)  # back to Sunday
    weeks: list[list[dict | None]] = []
    day = start
    while day <= today:
        row = (day.weekday() + 1) % 7
        if row == 0:
            weeks.append([None] * 7)
        weeks[-1][row] = {"date": day.isoformat(), "count": 0, "level": 0}
        day += dt.timedelta(days=1)
    return {"total": 0, "weeks": weeks}


def fetch_total_commits(token: str, created_at: dt.datetime) -> int:
    now = dt.datetime.now(dt.timezone.utc)
    cursor = created_at
    total = 0
    while cursor < now:
        try:
            next_year = cursor.replace(year=cursor.year + 1)
        except ValueError:
            next_year = cursor.replace(year=cursor.year + 1, day=28)
        end = min(next_year, now)
        data = graphql(token, COMMITS_QUERY, {
            "login": USERNAME,
            "from": cursor.isoformat().replace("+00:00", "Z"),
            "to": end.isoformat().replace("+00:00", "Z"),
        })
        cc = data["user"]["contributionsCollection"]
        total += int(cc.get("totalCommitContributions") or 0)
        total += int(cc.get("restrictedContributionsCount") or 0)
        cursor = end
    return total


def repo_line_totals(token: str, repo: str) -> tuple[int, int] | None:
    url = f"https://api.github.com/repos/{USERNAME}/{repo}/stats/contributors"
    try:
        data = api_json(url, token, attempts=4, delay=1.5)
    except Exception:
        return None
    if not isinstance(data, list):
        return None
    added = deleted = 0
    login = USERNAME.lower()
    for contributor in data:
        author = contributor.get("author") or {}
        if str(author.get("login", "")).lower() != login:
            continue
        for week in contributor.get("weeks", []):
            added += int(week.get("a", 0))
            deleted += int(week.get("d", 0))
    return added, deleted


def fetch_line_totals(token: str, repos: list[str]) -> tuple[int, int] | None:
    if not token or not repos:
        return None
    added = deleted = checked = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(repo_line_totals, token, repo) for repo in repos]
        for future in as_completed(futures):
            value = future.result()
            if value is not None:
                added += value[0]
                deleted += value[1]
                checked += 1
    return (added, deleted) if checked else None


def fetch_all(token: str | None) -> tuple[dict[str, int | None], dict, dt.date | None]:
    raw: dict[str, int | None] = {
        "repos": None, "contrib": None, "stars": None, "commits": None,
        "followers": None, "loc": None, "added": None, "deleted": None,
    }
    calendar: dict | None = None
    created_at: dt.date | None = None

    if token:
        try:
            user = graphql(token, MAIN_QUERY, {"login": USERNAME})["user"]
            created_dt = parse_dt(user["createdAt"])
            created_at = created_dt.date()
            raw["followers"] = int(user["followers"]["totalCount"])
            raw["repos"] = int(user["repositories"]["totalCount"])
            nodes = user["repositories"].get("nodes") or []
            raw["stars"] = sum(int(node.get("stargazerCount") or 0) for node in nodes)
            raw["contrib"] = int(user["repositoriesContributedTo"]["totalCount"])
            calendar = normalize_calendar(user["contributionsCollection"]["contributionCalendar"])
            repo_names = [str(node["name"]) for node in nodes if node.get("name")]

            try:
                raw["commits"] = fetch_total_commits(token, created_dt)
            except Exception as exc:
                print(f"Warning: committed total failed ({exc}).")
            try:
                lines = fetch_line_totals(token, repo_names)
                if lines:
                    added, deleted = lines
                    raw["added"], raw["deleted"] = added, deleted
                    raw["loc"] = added - deleted
            except Exception as exc:
                print(f"Warning: lines changed failed ({exc}).")
        except Exception as exc:
            print(f"Warning: GitHub GraphQL stats failed ({exc}).")

    # Public fallbacks (also make local previews useful without a token).
    try:
        public_user = api_json(f"https://api.github.com/users/{USERNAME}", None)
        if isinstance(public_user, dict):
            if created_at is None and public_user.get("created_at"):
                created_at = parse_dt(public_user["created_at"]).date()
            if raw["followers"] is None:
                raw["followers"] = int(public_user.get("followers") or 0)
    except Exception as exc:
        print(f"Warning: could not read public profile ({exc}).")

    if raw["repos"] is None or raw["stars"] is None:
        try:
            public_repos = api_json(
                f"https://api.github.com/users/{USERNAME}/repos?per_page=100&type=owner", None
            )
            if isinstance(public_repos, list):
                owned = [r for r in public_repos if not r.get("fork") and not r.get("private")]
                if raw["repos"] is None:
                    raw["repos"] = len(owned)
                if raw["stars"] is None:
                    raw["stars"] = sum(int(r.get("stargazers_count") or 0) for r in owned)
        except Exception as exc:
            print(f"Warning: could not read public repositories ({exc}).")

    if calendar is None:
        calendar = fetch_public_calendar() or placeholder_calendar()
    return raw, calendar, created_at


# ---------------------------------------------------------------------------
# ASCII art
# ---------------------------------------------------------------------------

# Colour codes used by assets/ascii/bonsai.colors.txt (same shape as bonsai.txt).
ART_COLOR_CODES = {
    "1": "art-leaf-d", "2": "art-leaf-m", "3": "art-leaf-l",
    "4": "art-trunk-d", "5": "art-trunk-m", "6": "art-trunk-l",
    "7": "art-pot-d", "8": "art-pot-m", "9": "art-pot-l",
    "s": "art-sun",
}


def _read_art_lines(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8-sig").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def load_ascii_art() -> tuple[list[list[tuple[str, str]]], str]:
    art_path = ASCII_DIR / "bonsai.txt"
    color_path = ASCII_DIR / "bonsai.colors.txt"
    if not art_path.exists() or not color_path.exists():
        raise SystemExit(f"Missing bonsai ASCII art in {ASCII_DIR}")
    art_lines = _read_art_lines(art_path)
    color_lines = _read_art_lines(color_path)
    if len(art_lines) != len(color_lines):
        raise SystemExit("bonsai.txt and bonsai.colors.txt must have the same number of lines")
    width = max([len(line) for line in art_lines] + [len(line) for line in color_lines])
    rows: list[list[tuple[str, str]]] = []
    for r, (line, codes) in enumerate(zip(art_lines, color_lines), 1):
        line = line.ljust(width)
        codes = codes.ljust(width, ".")
        row: list[tuple[str, str]] = []
        for ch, code in zip(line, codes):
            if ch == " ":
                row.append((ch, ""))
                continue
            if code not in ART_COLOR_CODES and code not in ". ":
                raise SystemExit(
                    f"Unknown bonsai colour code {code!r} on line {r} of {color_path.name}"
                )
            row.append((ch, ART_COLOR_CODES.get(code, "")))
        rows.append(row)
    return rows, "bonsai"


# ---------------------------------------------------------------------------
# Profile card
# ---------------------------------------------------------------------------

class Row:
    """A panel row assembled from fixed segments and elastic fills."""

    def __init__(self) -> None:
        self._segs: list[dict] = []

    def text(self, value: str, cls: str | None = None, eid: str | None = None) -> "Row":
        self._segs.append({"kind": "text", "v": str(value), "cls": cls, "id": eid})
        return self

    def key(self, value: str) -> "Row":
        parts = str(value).split(".")
        for i, part in enumerate(parts):
            if i:
                self.text(".")
            self.text(part, cls="key")
        return self

    def value(self, value: str, eid: str | None = None) -> "Row":
        return self.text(value, cls="value", eid=eid)

    def fill(self, char: str = ".", cls: str = "cc", eid: str | None = None) -> "Row":
        self._segs.append({"kind": "fill", "char": char, "cls": cls, "id": eid})
        return self

    def _fixed_len(self) -> int:
        return sum(len(s["v"]) for s in self._segs if s["kind"] == "text")

    def _fill_widths(self, width: int) -> dict[int, int]:
        fills = [i for i, s in enumerate(self._segs) if s["kind"] == "fill"]
        if not fills:
            return {}
        slack = width - self._fixed_len()
        if slack < len(fills):
            raise SystemExit(
                f"row too long for {width} cols: {self._plainish()!r}"
            )
        base, extra = divmod(slack, len(fills))
        return {idx: base + (1 if n < extra else 0) for n, idx in enumerate(fills)}

    def _plainish(self) -> str:
        return "".join(s.get("v", s.get("char", "")) for s in self._segs)

    def render(self, x: int, y: float, width: int) -> str:
        widths = self._fill_widths(width)
        out: list[str] = []
        total = 0
        for i, seg in enumerate(self._segs):
            body = seg["v"] if seg["kind"] == "text" else seg["char"] * widths[i]
            total += len(body)
            attrs = ""
            if seg["cls"]:
                attrs += f' class="{seg["cls"]}"'
            if seg["id"]:
                attrs += f' id="{seg["id"]}"'
            out.append(f"<tspan{attrs}>{esc(body)}</tspan>" if attrs else esc(body))
        if total != width:
            raise AssertionError(f"row rendered {total} cols, expected {width}")
        return f'<tspan x="{x}" y="{y:g}">{"".join(out)}</tspan>'


def info_row(key: str, value: str, eid: str | None = None) -> Row:
    return (
        Row().text(". ", cls="cc").key(key).text(":")
        .text(" ", cls="cc").fill().text(" ", cls="cc")
        .value(value, eid)
    )


def rule_row(label: str, bold: bool = False) -> Row:
    r = Row()
    r.text(label, cls="title" if bold else None)
    r.text(" -").fill("—", cls=None).text("-")
    return r


def art_metrics(cols: int) -> tuple[float, float]:
    font = ART_COL_WIDTH / (cols * ADVANCE)
    return font, font * ADVANCE / ART_CELL_ASPECT


def build_panel(x: int, y0: float, stats: dict[str, str], age_text: str) -> tuple[list[str], int]:
    rows: list[Row | None] = [rule_row(TITLE, bold=True)]
    for item in INFO:
        if item is None:
            rows.append(None)
            continue
        key, value = item
        if key == "Uptime":
            rows.append(info_row(key, age_text, eid="age_data"))
        else:
            rows.append(info_row(key, value))

    rows.append(None)
    rows.append(rule_row("- Contact"))
    rows.extend(info_row(k, v) for k, v in CONTACT)

    rows.append(None)
    rows.append(rule_row("- GitHub Stats"))
    rows.append(
        Row().text(". ", cls="cc").key("Repos").text(":")
        .text(" ", cls="cc").fill(eid="repo_data_dots").text(" ", cls="cc")
        .value(stats["repos"], "repo_data")
        .text(" {").text("Contributed", cls="key").text(": ")
        .value(stats["contrib"], "contrib_data").text("}")
        .text(" | ").key("Stars").text(":")
        .text(" ", cls="cc").fill(eid="star_data_dots").text(" ", cls="cc")
        .value(stats["stars"], "star_data")
    )
    rows.append(
        Row().text(". ", cls="cc").key("Commits").text(":")
        .text(" ", cls="cc").fill(eid="commit_data_dots").text(" ", cls="cc")
        .value(stats["commits"], "commit_data")
        .text(" | ").key("Followers").text(":")
        .text(" ", cls="cc").fill(eid="follower_data_dots").text(" ", cls="cc")
        .value(stats["followers"], "follower_data")
    )
    rows.append(
        Row().text(". ", cls="cc").key("Lines of Code").text(":")
        .text(" ", cls="cc").fill(eid="loc_data_dots").text(" ", cls="cc")
        .value(stats["loc"], "loc_data")
        .text(" ( ").text(stats["added"], cls="addColor", eid="loc_add")
        .text("++", cls="addColor").text(", ")
        .text(stats["deleted"], cls="delColor", eid="loc_del")
        .text("--", cls="delColor").text(" )")
    )

    out: list[str] = []
    for i, row in enumerate(rows):
        y = y0 + i * PANEL_LINE
        if row is None:
            out.append(f'<tspan x="{x}" y="{y:g}" class="cc">.</tspan>')
        else:
            out.append(row.render(x, y, PANEL_COLS))

    # A terminal left waiting for the next command; discrete steps blink.
    y = y0 + (len(rows) + 1) * PANEL_LINE
    out.append(
        f'<tspan x="{x}" y="{y:g}">'
        f'<tspan class="key">&gt; </tspan>'
        f'<tspan class="value">█'
        f'<animate attributeName="opacity" values="1;0" dur="1.06s"'
        f' calcMode="discrete" repeatCount="indefinite"/>'
        f'</tspan></tspan>'
    )
    return out, len(rows) + 2


def build_card(theme_name: str, art: list[list[tuple[str, str]]], stats: dict[str, str], age_text: str) -> str:
    c = THEMES[theme_name]
    art_cols = max(len(line) for line in art)
    art_font, art_line = art_metrics(art_cols)

    panel_x = int(MARGIN + ART_COL_WIDTH + GUTTER)
    _, panel_rows = build_panel(panel_x, 0.0, stats, age_text)

    panel_span = (panel_rows - 1) * PANEL_LINE
    art_span = (len(art) - 1) * art_line
    half = max(panel_span / 2 + LINE_PAD * PANEL_FONT, art_span / 2 + LINE_PAD * art_font)
    axis = MARGIN + half

    panel_lines, _ = build_panel(panel_x, axis - panel_span / 2 + LINE_MID * PANEL_FONT, stats, age_text)
    art_y0 = axis - art_span / 2 + LINE_MID * art_font

    width = int(panel_x + PANEL_COLS * PANEL_FONT * ADVANCE + MARGIN)
    height = round(2 * axis)

    def art_row(cells: list[tuple[str, str]]) -> str:
        end = len(cells)
        while end and cells[end - 1][0] == " ":
            end -= 1
        runs: list[tuple[str, str]] = []
        for ch, cls in cells[:end]:
            if runs and runs[-1][0] == cls:
                runs[-1] = (cls, runs[-1][1] + ch)
            else:
                runs.append((cls, ch))
        parts: list[str] = []
        for cls, text in runs:
            if cls:
                parts.append(f'<tspan class="{cls}">{esc(text)}</tspan>')
            else:
                parts.append(esc(text))
        return "".join(parts)

    art_tspans = "\n".join(
        f'<tspan x="{MARGIN}" y="{art_y0 + i * art_line:.2f}">{art_row(line)}</tspan>'
        for i, line in enumerate(art)
    )

    return f"""<?xml version='1.0' encoding='UTF-8'?>
<svg xmlns="http://www.w3.org/2000/svg" width="{width}px" height="{height}px"
     font-family="ConsolasFallback,Consolas,Menlo,monospace">
<style>
@font-face {{
  src: local('Consolas'), local('Consolas Bold');
  font-family: 'ConsolasFallback';
  font-display: swap;
  size-adjust: 109%;
}}
.key {{fill: {c['key']};}}
.value {{fill: {c['value']};}}
.title {{fill: {c['key']}; font-weight: bold;}}
.addColor {{fill: {c['add']};}}
.delColor {{fill: {c['del']};}}
.cc {{fill: {c['dots']};}}
.art-leaf-d {{fill: {c['art_leaf_d']};}}
.art-leaf-m {{fill: {c['art_leaf_m']};}}
.art-leaf-l {{fill: {c['art_leaf_l']};}}
.art-trunk-d {{fill: {c['art_trunk_d']};}}
.art-trunk-m {{fill: {c['art_trunk_m']};}}
.art-trunk-l {{fill: {c['art_trunk_l']};}}
.art-pot-d {{fill: {c['art_pot_d']};}}
.art-pot-m {{fill: {c['art_pot_m']};}}
.art-pot-l {{fill: {c['art_pot_l']};}}
.art-sun {{fill: {c['art_sun']};}}
text, tspan {{white-space: pre;}}
</style>
<rect width="{width}px" height="{height}px" fill="{c['bg']}" rx="15"/>
<text fill="{c['art']}" font-size="{art_font:.2f}px" class="ascii">
{art_tspans}
</text>
<text fill="{c['fg']}" font-size="{PANEL_FONT:g}px">
{chr(10).join(panel_lines)}
</text>
</svg>
"""


# ---------------------------------------------------------------------------
# Pixel link buttons
# ---------------------------------------------------------------------------

PX = 3
LINK_GAP = 14
SLOT_W = CANVAS_W / 3
BUTTON_W = (CANVAS_W - 2 * LINK_GAP) / 3
LINK_HEIGHT = 20 * PX
LABEL_FONT = 18
ICON_GAP = 12
OUTLINE_MIX = 0.18
assert BUTTON_W % PX == 0, "the button must be a whole number of pixels wide"

MONITOR = """
##########
#........#
#.#......#
#..#.....#
#.#......#
#........#
##########
....##....
..######..
"""

MONITOR_CURSOR = """
..........
..........
..........
..........
....###...
..........
..........
..........
..........
"""

ENVELOPE = """
##########
##......##
#.#....#.#
#..#..#..#
#...##...#
#........#
#........#
##########
"""

TELEGRAM = """
..........
####......
######....
####.###..
###...###.
##......##
###...###.
####.###..
######....
####......
"""


def bitmap(art: str) -> list[str]:
    return [line for line in art.strip("\n").split("\n") if line]


def sprite_path(rows: list[str], pw: float = 1.0, ph: float = 1.0) -> str:
    """Merge a bitmap into one path of horizontal pixel runs, centred on 0,0."""
    height = len(rows)
    width = max(len(row) for row in rows)
    x0, y0 = -width * pw / 2, -height * ph / 2
    parts: list[str] = []
    for y, row in enumerate(rows):
        x = 0
        while x < len(row):
            if row[x] != "#":
                x += 1
                continue
            run = x
            while run < len(row) and row[run] == "#":
                run += 1
            parts.append(
                f"M{x0 + x * pw:g} {y0 + y * ph:g}"
                f"h{(run - x) * pw:g}v{ph:g}h{-(run - x) * pw:g}z"
            )
            x = run
    return "".join(parts)


def loop(attr: str, values: list[str], dur: float) -> str:
    """A short free-running cycle, independent of the master clock."""
    n = len(values)
    keys = ";".join(f"{i / n:.4f}" for i in range(n))
    return (
        f'<animate attributeName="{attr}" values="{";".join(values)}" '
        f'keyTimes="{keys}" dur="{dur}s" calcMode="discrete" repeatCount="indefinite"/>'
    )


def twitch(offsets: list[tuple[int, int]], times: list[float], dur: float) -> str:
    """Whole-pixel jumps (in PX units) at the given fractions of a dur-second cycle."""
    values = ";".join(f"{dx * PX},{dy * PX}" for dx, dy in offsets)
    keys = ";".join(f"{t:g}" for t in times)
    return (
        f'<animateTransform attributeName="transform" type="translate" '
        f'values="{values}" keyTimes="{keys}" dur="{dur}s" '
        f'calcMode="discrete" repeatCount="indefinite"/>'
    )


def monitor_icon() -> str:
    return (
        f'<path d="{sprite_path(bitmap(MONITOR), PX, PX)}"/>'
        f'<path d="{sprite_path(bitmap(MONITOR_CURSOR), PX, PX)}">'
        f'{loop("opacity", ["1", "0"], 1.06)}</path>'
    )


def telegram_icon() -> str:
    fly = twitch([(0, 0), (1, -1), (0, 0)], [0, 0.78, 0.88], 2.4)
    return f'<g>{fly}<path d="{sprite_path(bitmap(TELEGRAM), PX, PX)}"/></g>'


def envelope_icon() -> str:
    rattle = twitch(
        [(0, 0), (-1, 0), (1, 0), (-1, 0), (1, 0), (0, 0)],
        [0, 0.7, 0.74, 0.78, 0.82, 0.86], 2.4,
    )
    return f'<g>{rattle}<path d="{sprite_path(bitmap(ENVELOPE), PX, PX)}"/></g>'


# (file name, label, accent, icon)
LINKS = (
    ("github", "GITHUB", "key", monitor_icon),
    ("telegram", "TELEGRAM", "value", telegram_icon),
    ("email", "EMAIL", "coral", envelope_icon),
)


def stepped(x: float, y: float, w: float, h: float) -> str:
    """A rectangle whose corners are cut by one pixel step."""
    return (
        f"M{x + PX:g} {y:g}h{w - 2 * PX:g}v{PX}h{PX}v{h - 2 * PX:g}h{-PX}v{PX}"
        f"h{-(w - 2 * PX):g}v{-PX}h{-PX}v{-(h - 2 * PX):g}h{PX}z"
    )


def build_link(theme_name: str, slot: int) -> str:
    c = THEMES[theme_name]
    _, label, accent_key, icon = LINKS[slot]
    accent = CLAUDE_CORAL[theme_name] if accent_key == "coral" else c[accent_key]

    x = slot * LINK_GAP / 3
    icon_w = 10 * PX
    label_w = len(label) * LABEL_FONT * ADVANCE
    left = x + (BUTTON_W - icon_w - ICON_GAP - label_w) / 2
    mid = (PX + LINK_HEIGHT - 2 * PX) / 2

    return f"""<?xml version='1.0' encoding='UTF-8'?>
<svg xmlns="http://www.w3.org/2000/svg" width="{SLOT_W:.3f}px" height="{LINK_HEIGHT}px"
     viewBox="0 0 {SLOT_W:.3f} {LINK_HEIGHT}" font-family="ConsolasFallback,Consolas,Menlo,monospace">
<style>
@font-face {{
  src: local('Consolas'), local('Consolas Bold');
  font-family: 'ConsolasFallback';
  font-display: swap;
  size-adjust: 109%;
}}
text {{white-space: pre;}}
.px {{shape-rendering: crispEdges;}}
</style>
<g class="px">
<path d="{stepped(x, 0, BUTTON_W, LINK_HEIGHT)}" fill="{mix(c['bg'], c['fg'], OUTLINE_MIX)}"/>
<path d="{stepped(x + PX, PX, BUTTON_W - 2 * PX, LINK_HEIGHT - 2 * PX)}" fill="{c['bg']}"/>
<rect x="{x + 2 * PX:g}" y="{LINK_HEIGHT - 2 * PX}" width="{BUTTON_W - 4 * PX:g}" height="{PX}" fill="{accent}"/>
<g fill="{accent}" transform="translate({left + icon_w / 2:.2f},{mid:g})">{icon()}</g>
</g>
<text x="{left + icon_w + ICON_GAP:.2f}" y="{mid + LINE_MID * LABEL_FONT:.2f}" font-size="{LABEL_FONT}px" fill="{c['fg']}">{label}</text>
</svg>
"""


# ---------------------------------------------------------------------------
# Pac-Man contribution board
# ---------------------------------------------------------------------------

U = 2
CELL = 14
PITCH = 18
RADIUS = 3
LABEL_COL = 38
HEADER_FONT = 14
LABEL_FONT_PAC = 12
LEVEL_MIX = (0.10, 0.30, 0.50, 0.72, 1.0)

STEP = 0.075
INTRO = 1.5
OUTRO = 1.8
EAT_AHEAD = 5
CHOMP = 0.24

# The chasers: three Claudes, each trailing Pac-Man and each with its own idle.
CAST = (
    (5, "blink", 0.34),
    (8, "wave", 0.30),
    (11, "hop", 0.38),
)
TRAIL = tuple(lag for lag, _, _ in CAST)
WAVE = 0.28
BLINK_EVERY = 2.4

MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
WEEKDAYS = {1: "Mon", 3: "Wed", 5: "Fri"}

PAC_OPEN = """
..#####..
.######..
######...
#####....
#####....
#####....
######...
.######..
..#####..
"""
PAC_HALF = """
..#####..
.#######.
#########
#######..
#####....
#######..
#########
.#######.
..#####..
"""
PAC_SHUT = """
..#####..
.#######.
#########
#########
#########
#########
#########
.#######.
..#####..
"""

CLAWD_BODY = """
..############..
..############..
..#..######..#..
..############..
..############..
..############..
..############..
..############..
................
................
"""
CLAWD_ARMS_DOWN = """
................
................
................
................
##............##
##............##
................
................
................
................
"""
CLAWD_ARMS_UP = """
................
................
##............##
##............##
................
................
................
................
................
................
"""
CLAWD_LEGS_A = """
................
................
................
................
................
................
................
................
..##.##..##.##..
..##........##..
"""
CLAWD_LEGS_B = """
................
................
................
................
................
................
................
................
..##.##..##.##..
.....##..##.....
"""
CLAWD_LIDS = """
................
................
...##......##...
................
................
................
................
................
................
................
"""
CLAWD_PX = (1.5, 1.5)


class Timeline:
    """Pac-Man's route: a zigzag across the seven weekday rows."""

    def __init__(self, weeks: int, left: float, top: float) -> None:
        self.left, self.top = left, top
        self.speed = PITCH / STEP

        pts: list[tuple[float, float]] = []
        for row in range(7):
            cols = (0, weeks - 1) if row % 2 == 0 else (weeks - 1, 0)
            pts += [(self.cx(cols[0]), self.cy(row)), (self.cx(cols[1]), self.cy(row))]
        pts.append((CANVAS_W + (max(TRAIL) + 2) * PITCH, self.cy(6)))
        self.points = pts

        self.dist = [0.0]
        for a, b in zip(pts, pts[1:]):
            self.dist.append(self.dist[-1] + abs(b[0] - a[0]) + abs(b[1] - a[1]))

        self.done = INTRO + (self.dist[-1] + max(TRAIL) * PITCH) / self.speed
        self.total = self.done + OUTRO

    def cx(self, col: int) -> float:
        return self.left + col * PITCH + CELL / 2

    def cy(self, row: int) -> float:
        return self.top + row * PITCH + CELL / 2

    def k(self, t: float) -> str:
        return f"{min(max(t / self.total, 0.0), 1.0):.5f}"

    def eat_time(self, col: int, row: int) -> float:
        seg = row * 2
        s = self.dist[seg] + abs(self.cx(col) - self.points[seg][0])
        return INTRO + max(0.0, s - EAT_AHEAD) / self.speed

    def motion(self, lag_cells: int = 0):
        lag = lag_cells * PITCH
        start = (self.points[0][0] - lag, self.points[0][1])
        route = [start] + self.points
        dist = [0.0] + [d + lag for d in self.dist]

        keys = [(0.0, start)]
        for d, point in zip(dist, route):
            t = INTRO + d / self.speed
            if (t, point) != keys[-1]:
                keys.append((t, point))

        heads = []
        for (t, a), (_, b) in zip(keys, keys[1:]):
            if a != b:
                heads.append((t, 0 if b[0] > a[0] else 180 if b[0] < a[0] else 90))
        heads[0] = (0.0, heads[0][1])
        return keys, heads


def anim_translate(tl: Timeline, keys) -> str:
    last = keys[-1][1]
    values = ";".join(f"{x:g},{y:g}" for _, (x, y) in keys) + f";{last[0]:g},{last[1]:g}"
    times = ";".join(tl.k(t) for t, _ in keys) + ";1"
    return (
        f'<animateTransform attributeName="transform" type="translate" '
        f'values="{values}" keyTimes="{times}" dur="{tl.total:.3f}s" '
        f'repeatCount="indefinite"/>'
    )


def anim_discrete(tl: Timeline, attr: str, values: list[str], times: list[float]) -> str:
    return (
        f'<animate attributeName="{attr}" values="{";".join(values)}" '
        f'keyTimes="{";".join(tl.k(t) for t in times)}" dur="{tl.total:.3f}s" '
        f'calcMode="discrete" repeatCount="indefinite"/>'
    )


def month_labels(weeks: list[list]) -> list[tuple[int, str]]:
    labels: list[tuple[int, str]] = []
    last = None
    for i, week in enumerate(weeks):
        day = next((d for d in week if d), None)
        if not day:
            continue
        month = dt.date.fromisoformat(day["date"]).month
        if month != last:
            labels.append((i, MONTHS[month - 1]))
            last = month
    return [lab for j, lab in enumerate(labels)
            if j + 1 == len(labels) or labels[j + 1][0] - lab[0] >= 3]


def build_pacman(theme_name: str, cal: dict) -> str:
    c = THEMES[theme_name]
    weeks = cal["weeks"]
    ramp = [mix(c["bg"], c["fg"], t) for t in LEVEL_MIX]

    left = MARGIN + LABEL_COL
    header_y = MARGIN + HEADER_FONT
    months_y = header_y + 26
    top = months_y + 8
    grid_bottom = top + 6 * PITCH + CELL
    legend_y = grid_bottom + 24
    height = legend_y + MARGIN

    tl = Timeline(len(weeks), left, top)
    cells: list[str] = []
    sprites: list[str] = []

    base: list[str] = []
    for col, week in enumerate(weeks):
        for row, day in enumerate(week):
            if day:
                base.append(
                    f'<use href="#d" x="{left + col * PITCH:g}" y="{top + row * PITCH:g}"/>'
                )
    cells.append(f'<g fill="{ramp[0]}">{"".join(base)}</g>')

    eaten: list[tuple[float, int]] = []
    for col, week in enumerate(weeks):
        for row, day in enumerate(week):
            if not day or not day["level"]:
                continue
            t = tl.eat_time(col, row)
            eaten.append((t, day["count"]))
            cells.append(
                f'<use href="#d" x="{left + col * PITCH:g}" y="{top + row * PITCH:g}" '
                f'fill="{ramp[day["level"]]}">'
                f'{anim_discrete(tl, "visibility", ["visible", "hidden"], [0.0, t])}</use>'
            )

    layer = {name: sprite_path(bitmap(art), *CLAWD_PX) for name, art in (
        ("body", CLAWD_BODY), ("arms_down", CLAWD_ARMS_DOWN), ("arms_up", CLAWD_ARMS_UP),
        ("legs_a", CLAWD_LEGS_A), ("legs_b", CLAWD_LEGS_B), ("lids", CLAWD_LIDS),
    )}

    def flip(a: str, b: str, dur: float) -> str:
        return (
            f'<path d="{layer[a]}">{loop("opacity", ["1", "0"], dur)}</path>'
            f'<path d="{layer[b]}" opacity="0">{loop("opacity", ["0", "1"], dur)}</path>'
        )

    for lag, trait, stride in CAST:
        keys, _ = tl.motion(lag)
        parts = [f'<path d="{layer["body"]}"/>', flip("legs_a", "legs_b", stride)]
        parts.append(flip("arms_down", "arms_up", WAVE) if trait == "wave"
                     else f'<path d="{layer["arms_down"]}"/>')
        if trait == "blink":
            parts.append(
                f'<path d="{layer["lids"]}" opacity="0"><animate attributeName="opacity" '
                f'values="0;1;0" keyTimes="0;0.93;0.98" dur="{BLINK_EVERY}s" '
                f'calcMode="discrete" repeatCount="indefinite"/></path>'
            )
        body = "".join(parts)
        if trait == "hop":
            body = (
                f'<g><animateTransform attributeName="transform" type="translate" '
                f'values="0,0;0,{-CLAWD_PX[1]:g}" keyTimes="0;0.5" dur="{stride}s" '
                f'calcMode="discrete" repeatCount="indefinite"/>{body}</g>'
            )
        sprites.append(
            f'<g>{anim_translate(tl, keys)}<g fill="{CLAUDE_CORAL[theme_name]}">{body}</g></g>'
        )

    keys, heads = tl.motion(0)
    rot = (
        f'<animateTransform attributeName="transform" type="rotate" '
        f'values="{";".join(str(h) for _, h in heads)}" '
        f'keyTimes="{";".join(tl.k(t) for t, _ in heads)}" dur="{tl.total:.3f}s" '
        f'calcMode="discrete" repeatCount="indefinite"/>'
    )
    idle = anim_discrete(tl, "visibility", ["visible", "hidden"], [0.0, INTRO])
    moving = anim_discrete(tl, "visibility", ["hidden", "visible"], [0.0, INTRO])
    frames = "".join(
        f'<path d="{sprite_path(bitmap(art))}">'
        f'{loop("opacity", [str(v) for v in vis], CHOMP)}</path>'
        for art, vis in ((PAC_OPEN, (1, 0, 0, 0)), (PAC_HALF, (0, 1, 0, 1)), (PAC_SHUT, (0, 0, 1, 0)))
    )
    sprites.append(
        f'<g>{anim_translate(tl, keys)}<g fill="{c["key"]}">{rot}'
        f'<g>{idle}<path d="{sprite_path(bitmap(PAC_OPEN))}"/></g>'
        f'<g visibility="hidden">{moving}{frames}</g></g></g>'
    )

    eaten.sort()
    steps: list[tuple[float, int]] = [(0.0, 0)]
    score = 0
    for t, count in eaten:
        if count:
            score += count
            steps.append((t, score))
    width = len(f"{cal['total']:,}")
    number: list[str] = []
    if len(steps) == 1:
        number.append(
            f'<tspan x="{MARGIN:g}" visibility="visible">{steps[0][1]:>{width},}</tspan>'
        )
    else:
        for i, (t, value) in enumerate(steps):
            nxt = steps[i + 1][0] if i + 1 < len(steps) else None
            if i == 0:
                vals, times = ["visible", "hidden"], [0.0, nxt]
            elif nxt is None:
                vals, times = ["hidden", "visible"], [0.0, t]
            else:
                vals, times = ["hidden", "visible", "hidden"], [0.0, t, nxt]
            number.append(
                f'<tspan x="{MARGIN:g}" visibility="{"visible" if i == 0 else "hidden"}">'
                f'{anim_discrete(tl, "visibility", vals, times)}{value:>{width},}</tspan>'
            )
    words_x = MARGIN + width * HEADER_FONT * ADVANCE

    months = "".join(
        f'<text x="{left + col * PITCH:g}" y="{months_y:g}">{name}</text>'
        for col, name in month_labels(weeks)
    )
    days = "".join(
        f'<text x="{MARGIN:g}" y="{tl.cy(row) + LABEL_FONT_PAC * 0.35:g}">{name}</text>'
        for row, name in WEEKDAYS.items()
    )

    grid_right = left + (len(weeks) - 1) * PITCH + CELL
    more_w = 4 * LABEL_FONT_PAC * ADVANCE
    swatch_x = grid_right - more_w - 6 - (5 * PITCH - (PITCH - CELL))
    swatches = "".join(
        f'<rect x="{swatch_x + i * PITCH:g}" y="{legend_y - CELL + 3:g}" '
        f'width="{CELL}" height="{CELL}" rx="{RADIUS}" fill="{ramp[i]}"/>'
        for i in range(5)
    )

    return f"""<?xml version='1.0' encoding='UTF-8'?>
<svg xmlns="http://www.w3.org/2000/svg" width="{CANVAS_W}px" height="{height:g}px"
     font-family="ConsolasFallback,Consolas,Menlo,monospace">
<style>
@font-face {{
  src: local('Consolas'), local('Consolas Bold');
  font-family: 'ConsolasFallback';
  font-display: swap;
  size-adjust: 109%;
}}
text, tspan {{white-space: pre;}}
.px {{shape-rendering: crispEdges;}}
</style>
<defs><rect id="d" width="{CELL}" height="{CELL}" rx="{RADIUS}"/></defs>
<rect width="{CANVAS_W}px" height="{height:g}px" fill="{c['bg']}" rx="15"/>
<text y="{header_y:g}" font-size="{HEADER_FONT}px" fill="{c['fg']}">{"".join(number)}</text>
<text x="{words_x:g}" y="{header_y:g}" font-size="{HEADER_FONT}px" fill="{c['fg']}"> contributions in the last year</text>
<g font-size="{LABEL_FONT_PAC}px" fill="{c['dots']}">{months}{days}
<text x="{swatch_x - 6:g}" y="{legend_y:g}" text-anchor="end">Less</text>
<text x="{grid_right - more_w:g}" y="{legend_y:g}">More</text>
</g>
{swatches}
{"".join(cells)}
<g class="px">{"".join(sprites)}</g>
</svg>
"""


# ---------------------------------------------------------------------------
# Validation + main
# ---------------------------------------------------------------------------

def validate_smil(svg: str) -> int:
    root = ET.fromstring(svg.split("?>", 1)[1])
    count = 0
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag not in ("animate", "animateTransform") or "keyTimes" not in el.attrib:
            continue
        count += 1
        keys = [float(k) for k in el.attrib["keyTimes"].split(";")]
        values = el.attrib["values"].split(";")
        where = f"{tag} {el.attrib.get('attributeName')}"
        if len(keys) != len(values):
            raise AssertionError(f"{where}: {len(keys)} keyTimes for {len(values)} values")
        if keys[0] != 0:
            raise AssertionError(f"{where}: first keyTime must be 0")
        if any(b < a for a, b in zip(keys, keys[1:])):
            raise AssertionError(f"{where}: keyTimes decrease")
        if keys[-1] > 1:
            raise AssertionError(f"{where}: keyTime past 1")
        if el.attrib.get("calcMode", "linear") != "discrete" and keys[-1] != 1:
            raise AssertionError(f"{where}: interpolated animation must end at keyTime 1")
        if re.search(r"nan|inf", el.attrib.get("values", ""), re.I):
            raise AssertionError(f"{where}: non-finite value")
    return count


def main() -> None:
    token = (
        os.environ.get("TOKEN")
        or os.environ.get("STATS_TOKEN")
        or os.environ.get("GITHUB_TOKEN")
        or ""
    ).strip() or None

    raw_stats, calendar, created_at = fetch_all(token)
    stats = fmt_stats(raw_stats)
    age_text = uptime(BIRTHDAY if BIRTHDAY is not None else created_at)

    art, art_name = load_ascii_art()
    cols = max(len(line) for line in art)
    print(f"ASCII art: {art_name} ({len(art)} lines, {cols} cols)")
    print(f"Uptime   : {age_text}")
    print(f"Calendar : {len(calendar['weeks'])} weeks, {calendar['total']} contributions")

    for theme in THEMES:
        svg = build_card(theme, art, stats, age_text)
        checked = validate_smil(svg)
        path = ROOT / f"{theme}_mode.svg"
        path.write_text(svg, encoding="utf-8", newline="\n")
        print(f"Wrote {path.name} ({checked} animations validated)")

    for theme in THEMES:
        for slot, (name, *_) in enumerate(LINKS):
            svg = build_link(theme, slot)
            checked = validate_smil(svg)
            path = ROOT / f"link_{name}_{theme}.svg"
            path.write_text(svg, encoding="utf-8", newline="\n")
            print(f"Wrote {path.name} ({checked} animations validated)")

    for theme in THEMES:
        svg = build_pacman(theme, calendar)
        checked = validate_smil(svg)
        path = ROOT / f"pacman_{theme}.svg"
        path.write_text(svg, encoding="utf-8", newline="\n")
        print(f"Wrote {path.name} ({checked} animations validated)")

    if not token:
        print("No TOKEN/STATS_TOKEN/GITHUB_TOKEN set: token-only stats appear as '--'.")
    if not any(raw_stats.get(k) is not None for k in ("commits", "contrib", "loc")):
        print("Some private/GraphQL stats will fill in when the Action runs with a token.")


if __name__ == "__main__":
    main()
