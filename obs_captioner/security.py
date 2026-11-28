"""Security hardening, input validation, and API authentication."""

import hmac
import html
import ipaddress
import logging
import re
import time
from typing import Any, Dict, Optional, Tuple

try:
    from aiohttp import web
except ImportError:
    web = None

logger = logging.getLogger("obs_captioner.security")

# Maximum string lengths to prevent memory / ReDoS attacks
MAX_CUSTOM_WORD_LENGTH = 80
MAX_TEXT_PAYLOAD_LENGTH = 5000
FORBIDDEN_PATH_CHARS = re.compile(r'[\\/*?:"<>|]')


def sanitize_text(text: str, max_len: int = MAX_TEXT_PAYLOAD_LENGTH) -> str:
    """Sanitize and truncate generic text inputs."""
    if not isinstance(text, str):
        return ""
    clean = text.strip()[:max_len]
    return clean


def escape_html(text: str) -> str:
    """Strict HTML escaping for browser overlay safety."""
    if not text:
        return ""
    return html.escape(text, quote=True)


def sanitize_filename(filename: str, default: str = "captions.srt") -> str:
    """Sanitize filename to prevent directory traversal attacks."""
    if not filename:
        return default
    # Remove directory separators and path traversal sequences
    clean = filename.replace("..", "").replace("/", "").replace("\\", "")
    clean = FORBIDDEN_PATH_CHARS.sub("_", clean)
    clean = clean.strip()
    return clean if clean else default


def validate_censor_term(term: str) -> Tuple[bool, str]:
    """Validate and sanitize a custom blacklist/whitelist word."""
    if not term or not isinstance(term, str):
        return False, "Term cannot be empty."
    
    clean = term.strip()
    if len(clean) > MAX_CUSTOM_WORD_LENGTH:
        return False, f"Term is too long (max {MAX_CUSTOM_WORD_LENGTH} characters)."
    
    # Check for excessive special characters that could cause ReDoS
    special_char_count = sum(1 for c in clean if not c.isalnum() and not c.isspace())
    if special_char_count > 10:
        return False, "Term contains too many special characters."
    
    return True, clean


class SimpleRateLimiter:
    """Sliding-window in-memory rate limiter per IP address."""

    def __init__(self, max_requests: int = 60, window_seconds: float = 60.0):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._clients: Dict[str, list] = {}

    def is_allowed(self, client_ip: str) -> bool:
        now = time.time()
        cutoff = now - self.window_seconds

        # Prune empty/expired client IP entries to prevent memory growth over long uptimes
        expired_ips = [
            ip for ip, timestamps in self._clients.items()
            if not timestamps or timestamps[-1] <= cutoff
        ]
        for ip in expired_ips:
            del self._clients[ip]

        timestamps = self._clients.setdefault(client_ip, [])
        timestamps[:] = [t for t in timestamps if t > cutoff]
        
        if len(timestamps) >= self.max_requests:
            return False
        
        timestamps.append(now)
        return True


def get_header_ci(request: Any, name: str) -> Optional[str]:
    """Safely look up a header value case-insensitively across Request, dict, and mock objects."""
    headers = getattr(request, "headers", None)
    if headers is None:
        return None
    getter = getattr(headers, "get", None)
    if not callable(getter):
        return None
    val = getter(name)
    if isinstance(val, str):
        return val
    items_fn = getattr(headers, "items", None)
    if callable(items_fn):
        target = name.lower()
        try:
            for k, v in items_fn():
                if isinstance(k, str) and k.lower() == target and isinstance(v, str):
                    return v
        except Exception:
            pass
    return None


def get_query_param(request: Any, name: str) -> str:
    """Safely look up a query parameter string across Request, dict, and mock objects."""
    query = getattr(request, "query", None)
    if query is None:
        return ""
    getter = getattr(query, "get", None)
    if not callable(getter):
        return ""
    val = getter(name)
    return val if isinstance(val, str) else ""


def _parse_ip_address(raw: str) -> Optional[ipaddress._BaseAddress]:
    """Parse IPv4/IPv6 strings (stripping optional brackets, port, and zone ID)."""
    if not isinstance(raw, str):
        return None
    s = raw.strip().strip('"').strip("'")
    if not s:
        return None
    if s.startswith("["):
        end = s.find("]")
        if end == -1:
            return None
        s = s[1:end]
    elif s.count(":") == 1:
        host_part, port_part = s.split(":", 1)
        if port_part.isdigit():
            s = host_part
    if "%" in s:
        s = s.split("%", 1)[0]
    try:
        addr = ipaddress.ip_address(s)
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return addr


def is_loopback_ip(raw: str) -> bool:
    """Return True if raw parses as a loopback IPv4 or IPv6 address."""
    addr = _parse_ip_address(raw)
    return bool(addr and addr.is_loopback)


def _is_loopback_host(raw: str) -> bool:
    """Return True if host[:port] refers to localhost or a loopback IP."""
    if not isinstance(raw, str):
        return False
    s = raw.strip()
    if not s:
        return False
    if s.startswith("["):
        end = s.find("]")
        if end == -1:
            return False
        host_part = s[1:end]
        rest = s[end + 1:]
        if rest and not (rest.startswith(":") and rest[1:].isdigit()):
            return False
    elif s.count(":") == 1:
        host_part, port_part = s.split(":", 1)
        if not port_part.isdigit():
            return False
    else:
        host_part = s
    if host_part.lower() == "localhost":
        return True
    return is_loopback_ip(host_part)


def is_loopback_request(request: Any) -> bool:
    """Return True only for direct local loopback requests without non-loopback proxy headers."""
    if request is None:
        return False

    xff = get_header_ci(request, "X-Forwarded-For")
    if xff is not None:
        hop = xff.split(",")[-1].strip()
        if not hop or not is_loopback_ip(hop):
            return False

    x_real_ip = get_header_ci(request, "X-Real-IP")
    if x_real_ip is not None and not is_loopback_ip(x_real_ip):
        return False

    if get_header_ci(request, "CF-Connecting-IP") is not None:
        return False

    forwarded = get_header_ci(request, "Forwarded")
    if forwarded is not None:
        last_hop = forwarded.split(",")[-1]
        for_val = None
        for part in last_hop.split(";"):
            k, sep, v = part.strip().partition("=")
            if sep and k.strip().lower() == "for":
                for_val = v.strip()
                break
        if not for_val or not is_loopback_ip(for_val):
            return False

    xfh = get_header_ci(request, "X-Forwarded-Host")
    if xfh is not None:
        host_item = xfh.split(",")[-1].strip()
        if not _is_loopback_host(host_item):
            return False

    remote = getattr(request, "remote", None)
    if remote is None:
        return False
    if not isinstance(remote, str):
        return True
    return is_loopback_ip(remote)


def extract_bearer_token(request: Any) -> str:
    """Extract bearer token from Authorization header if present."""
    auth_header = (get_header_ci(request, "Authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return ""


def require_api_auth(config_api_key: str, *, allow_loopback_when_unset: bool = False):
    """Decorator / helper to verify API authentication if configured."""
    def check_auth(request: web.Request) -> bool:
        if not config_api_key:
            return is_loopback_request(request) if allow_loopback_when_unset else True

        config_bytes = config_api_key.encode("utf-8")

        token = extract_bearer_token(request)
        if token and hmac.compare_digest(token.encode("utf-8"), config_bytes):
            return True

        x_api_key = (get_header_ci(request, "X-API-Key") or "").strip()
        if x_api_key and hmac.compare_digest(x_api_key.encode("utf-8"), config_bytes):
            return True

        query_key = get_query_param(request, "api_key").strip()
        if query_key and hmac.compare_digest(query_key.encode("utf-8"), config_bytes):
            return True

        return False
    return check_auth
