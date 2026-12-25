"""Shared configuration, constants and logging for the OmniSave backend."""

import logging
import os
import re
import shutil
import tempfile

# Logging is OFF by default unless explicitly enabled via ENABLE_LOGGING=true
ENABLE_LOGGING = os.environ.get('ENABLE_LOGGING', 'False').lower() in ('true', '1')

logging.basicConfig(
    level=logging.INFO if ENABLE_LOGGING else logging.CRITICAL,
    format='[%(asctime)s] %(levelname)s in %(module)s: %(message)s',
)
logger = logging.getLogger('OmniSave')

if not ENABLE_LOGGING:
    logging.getLogger('werkzeug').setLevel(logging.CRITICAL)
    logging.getLogger('waitress').setLevel(logging.CRITICAL)

try:
    import yt_dlp
except ImportError:
    yt_dlp = None

# Overridable so containers can point this at a mounted/persistent volume
DOWNLOAD_DIR = os.path.abspath(
    os.environ.get('DOWNLOAD_DIR') or os.path.join(tempfile.gettempdir(), 'dora_downloads')
)
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

MAX_FILE_SIZE_BYTES = int(os.environ.get('MAX_FILE_SIZE_MB', 500)) * 1024 * 1024
FILE_TTL_SECONDS = max(60, int(os.environ.get('FILE_TTL_SECONDS', 3600)))
CLEANUP_INTERVAL_SECONDS = min(600, max(60, FILE_TTL_SECONDS // 2))

# Allow explicit FFMPEG_LOCATION override for Docker/Windows setups
FFMPEG_PATH = os.environ.get('FFMPEG_LOCATION') or shutil.which('ffmpeg')
FFMPEG_AVAILABLE = bool(FFMPEG_PATH and (os.path.isfile(FFMPEG_PATH) or shutil.which(FFMPEG_PATH)))

DEFAULT_USER_AGENT = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
)

IGNORED_EXTENSIONS = {'.part', '.ytdl', '.temp', '.tmp'}
VALID_MP3_BITRATES = {'128', '192', '256', '320'}

AUDIO_PRESETS = {
    'mp3_320': {'codec': 'mp3', 'quality': '320', 'label': 'MP3 Audio (320 kbps — Best)', 'ext': 'mp3'},
    'mp3_256': {'codec': 'mp3', 'quality': '256', 'label': 'MP3 Audio (256 kbps — High)', 'ext': 'mp3'},
    'mp3_192': {'codec': 'mp3', 'quality': '192', 'label': 'MP3 Audio (192 kbps — Standard)', 'ext': 'mp3'},
    'mp3_128': {'codec': 'mp3', 'quality': '128', 'label': 'MP3 Audio (128 kbps — Compact)', 'ext': 'mp3'},
    'bestaudio': {'codec': 'mp3', 'quality': '320', 'label': 'MP3 Audio (320 kbps — Best)', 'ext': 'mp3'},
    'mp3': {'codec': 'mp3', 'quality': '320', 'label': 'MP3 Audio (320 kbps — Best)', 'ext': 'mp3'},
    'm4a': {'codec': 'm4a', 'quality': '0', 'label': 'M4A Original Audio', 'ext': 'm4a'},
}

PLATFORM_RULES = (
    (('youtube.com', 'youtu.be'), {'name': 'YouTube', 'icon': 'youtube', 'color': '#FF0000'}),
    (('instagram.com',), {'name': 'Instagram', 'icon': 'instagram', 'color': '#E1306C'}),
    (('tiktok.com',), {'name': 'TikTok', 'icon': 'tiktok', 'color': '#00F2FE'}),
    (('twitter.com', 'x.com'), {'name': 'Twitter / X', 'icon': 'twitter', 'color': '#1DA1F2'}),
    (('pinterest.com', 'pin.it'), {'name': 'Pinterest', 'icon': 'pinterest', 'color': '#E60023'}),
    (('facebook.com', 'fb.watch'), {'name': 'Facebook', 'icon': 'facebook', 'color': '#1877F2'}),
    (('vimeo.com',), {'name': 'Vimeo', 'icon': 'vimeo', 'color': '#1AB7EA'}),
    (('reddit.com', 'redd.it'), {'name': 'Reddit', 'icon': 'reddit', 'color': '#FF4500'}),
    (('soundcloud.com',), {'name': 'SoundCloud', 'icon': 'soundcloud', 'color': '#FF5500'}),
)

ALLOWED_FORMAT_ID_RE = re.compile(r'^[A-Za-z0-9._\-]+$')
FILE_ID_RE = re.compile(r'^[0-9a-f]{12}\.[A-Za-z0-9]{1,8}$')
CONTROL_CHARS_RE = re.compile(r'[\r\n\x00-\x1f\x7f]')
