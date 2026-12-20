"""Pure helpers for whole-site mode: which links to follow, and the llms.txt files."""
from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit

SKIP_EXT = (".pdf", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".mp4",
            ".mp3", ".css", ".js", ".json", ".xml", ".ico", ".dmg", ".exe", ".gz")


def canonical(url: str) -> str:
    p = urlsplit(url)
    path = p.path or "/"
    if path != "/" and path.endswith("/"):
        path = path[:-1]
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), path, p.query, ""))


def scope_of(start_url: str) -> tuple[str, str]:
    """Host and path prefix: https://x.com/docs/intro -> ("x.com", "/docs/")."""
    p = urlsplit(start_url)
    path = p.path or "/"
    if not path.endswith("/"):
        path = path.rsplit("/", 1)[0] + "/"
    return p.netloc.lower(), path


def in_scope(url: str, scope: tuple[str, str]) -> bool:
    p = urlsplit(url)
    host, prefix = scope
    if p.netloc.lower() != host or p.scheme not in ("http", "https"):
        return False
    if p.path.lower().endswith(SKIP_EXT):
        return False
    path = p.path if p.path.endswith("/") else p.path + "/"
    return path.startswith(prefix)


def build_llms_txt(site_name: str, start_url: str, pages: list[dict]) -> str:
    lines = [f"# {site_name}", "", f"> Pages read from {start_url}", "", "## Pages", ""]
    for p in pages:
        title = (p.get("title") or p["url"]).replace("[", "(").replace("]", ")")
        lines.append(f"- [{title}]({p['url']})")
    return "\n".join(lines) + "\n"


def build_llms_full_txt(site_name: str, pages: list[dict]) -> str:
    parts = [f"# {site_name}\n"]
    for p in pages:
        parts.append(f"\n---\n\nSource: {p['url']}\n\n# {p.get('title') or p['url']}\n\n{p['markdown']}\n")
    return "".join(parts)
