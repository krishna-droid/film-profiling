import re
from urllib.parse import parse_qs, urlsplit

from .exceptions import InvalidURL
from .models import Film


def validate_film_url(url: str) -> Film:
    """Accept supported single public-video URL shapes and normalize their identity."""
    if any(char.isspace() for char in url):
        raise InvalidURL("Film URL must not contain whitespace.")
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        raise InvalidURL("Malformed film URL.") from None
    if (
        parts.scheme not in {"http", "https"}
        or parts.username is not None
        or port is not None
    ):
        raise InvalidURL("Use a standard YouTube or Vimeo HTTP(S) URL.")

    query = parse_qs(parts.query, keep_blank_values=True)
    path = parts.path.rstrip("/")
    if host in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}:
        if "list" in query or path == "/playlist":
            raise InvalidURL("Playlists are unsupported. Use a standalone film URL.")
        if host == "youtu.be":
            candidate = path.removeprefix("/")
        elif path == "/watch":
            ids = query.get("v", [])
            candidate = ids[0] if len(ids) == 1 else ""
        else:
            match = re.fullmatch(r"/(?:shorts|embed|live)/([^/]+)", path)
            candidate = match[1] if match else ""
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", candidate):
            return Film("youtube", candidate)
    elif host in {"vimeo.com", "www.vimeo.com", "player.vimeo.com"}:
        pattern = (
            r"/video/([0-9]{1,20})" if host == "player.vimeo.com" else r"/([0-9]{1,20})"
        )
        match = re.fullmatch(pattern, path)
        if match and "h" not in query:
            return Film("vimeo", match[1])
    raise InvalidURL("Use a single public YouTube or Vimeo film URL.")
