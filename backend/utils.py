import ipaddress
import math
import re
import socket
import urllib.parse

from backend.config import CONTROL_CHARS_RE, PLATFORM_RULES


def _host_matches(hostname: str, domain: str) -> bool:
    return hostname == domain or hostname.endswith(f'.{domain}')


def detect_platform(url: str) -> dict:
    hostname = (urllib.parse.urlparse(url).hostname or '').lower()
    for domains, meta in PLATFORM_RULES:
        if any(_host_matches(hostname, d) for d in domains):
            return dict(meta)
    return {'name': 'Web Media', 'icon': 'globe', 'color': '#6366F1'}


def validate_url(url: str) -> tuple[bool, str | None]:
    if not url or not isinstance(url, str):
        return False, 'URL cannot be empty'
    if len(url) > 2048:
        return False, 'URL is too long'

    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ('http', 'https'):
        return False, 'Only HTTP and HTTPS URLs are allowed'

    hostname = (parsed.hostname or '').lower()
    if not hostname:
        return False, 'URL must include a valid hostname'

    if hostname == 'localhost' or hostname.endswith('.local'):
        return False, 'Access to local/internal network resources is blocked'

    try:
        addr_info = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return False, 'Hostname could not be resolved'

    if not addr_info:
        return False, 'Hostname could not be resolved'

    for _, _, _, _, sockaddr in addr_info:
        raw_ip = sockaddr[0].split('%')[0]
        try:
            ip = ipaddress.ip_address(raw_ip)
        except ValueError:
            return False, 'Invalid resolved IP address'

        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped

        if not ip.is_global:
            return False, 'Access to local/internal network resources is blocked'

    return True, None


def parse_timestamp_seconds(ts_value) -> tuple[float | None, str | None]:
    """Parse HH:MM:SS, MM:SS, or numeric seconds into (float | None, error | None)."""
    if ts_value is None:
        return None, None
    if isinstance(ts_value, bool):
        return None, 'Invalid timestamp value'

    ts_str = str(ts_value).strip()
    if not ts_str:
        return None, None

    parts = ts_str.split(':')
    if len(parts) > 3:
        return None, f'Invalid timestamp format: {ts_str}'

    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None, f'Invalid timestamp format: {ts_str}'

    if any(not math.isfinite(n) or n < 0 for n in nums):
        return None, 'Timestamps must be finite non-negative numbers'

    if len(nums) == 3:
        hrs, mins, secs = nums
        if not hrs.is_integer() or not mins.is_integer() or mins >= 60 or secs >= 60:
            return None, f'Invalid timestamp format: {ts_str}'
        return hrs * 3600 + mins * 60 + secs, None
    if len(nums) == 2:
        mins, secs = nums
        if not mins.is_integer() or secs >= 60:
            return None, f'Invalid timestamp format: {ts_str}'
        return mins * 60 + secs, None
    return nums[0], None


def sanitize_filename(title: str | None, fallback: str = 'downloaded_media', max_len: int = 60) -> str:
    cleaned = CONTROL_CHARS_RE.sub('', str(title or ''))
    cleaned = re.sub(r'[^\w\s-]', '', cleaned).strip()
    cleaned = re.sub(r'[\s_]+', '_', cleaned).strip('._-')
    if not cleaned:
        return fallback
    return cleaned[:max_len].rstrip('._-') or fallback


def format_duration(duration: int | float | None) -> str | None:
    if duration is None or duration < 0:
        return None
    mins, secs = divmod(int(duration), 60)
    hrs, mins = divmod(mins, 60)
    return f'{hrs}:{mins:02d}:{secs:02d}' if hrs > 0 else f'{mins}:{secs:02d}'


def format_views(view_count: int | None) -> str | None:
    if view_count is None or view_count < 0:
        return None
    if view_count >= 1_000_000:
        return f'{round(view_count / 1_000_000, 1)}M views'
    if view_count >= 1_000:
        return f'{round(view_count / 1_000, 1)}K views'
    return f'{view_count} views'


def format_size(num_bytes: int | float | None) -> str | None:
    if not num_bytes or num_bytes <= 0:
        return None
    if num_bytes >= 1024 * 1024:
        return f'~{num_bytes / (1024 * 1024):.1f} MB'
    return f'~{max(1, round(num_bytes / 1024))} KB'
