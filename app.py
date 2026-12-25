import argparse
import ipaddress
import logging
import math
import os
import re
import shutil
import socket
import tempfile
import threading
import time
import urllib.parse
import uuid

from flask import Flask, jsonify, render_template, request, send_file
from flask_cors import CORS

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

app = Flask(__name__, static_folder='static', template_folder='templates')
app.config['MAX_CONTENT_LENGTH'] = 1 * 1024 * 1024  # 1 MB max JSON payload

cors_origins_env = os.environ.get('CORS_ORIGINS', '*').strip()
cors_origins = (
    [o.strip() for o in cors_origins_env.split(',') if o.strip()]
    if cors_origins_env != '*'
    else '*'
)
CORS(app, origins=cors_origins)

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

_cleanup_lock = threading.Lock()
_cleanup_started = False


def _cleanup_expired_files():
    """Remove files in DOWNLOAD_DIR older than FILE_TTL_SECONDS."""
    now = time.time()
    try:
        for entry in os.scandir(DOWNLOAD_DIR):
            if not entry.is_file(follow_symlinks=False):
                continue
            try:
                if now - entry.stat(follow_symlinks=False).st_mtime > FILE_TTL_SECONDS:
                    os.remove(entry.path)
            except OSError:
                pass
    except OSError:
        pass


def _cleanup_job_files(filename_base, keep_path=None):
    """Remove partial/leftover files for a specific download job."""
    keep_abs = os.path.abspath(keep_path) if keep_path else None
    try:
        for entry in os.scandir(DOWNLOAD_DIR):
            if not entry.is_file(follow_symlinks=False):
                continue
            stem = os.path.splitext(entry.name)[0]
            if stem == filename_base or entry.name.startswith(f'{filename_base}.'):
                if keep_abs and os.path.abspath(entry.path) == keep_abs:
                    continue
                try:
                    os.remove(entry.path)
                except OSError:
                    pass
    except OSError:
        pass


def _cleanup_loop():
    while True:
        _cleanup_expired_files()
        time.sleep(CLEANUP_INTERVAL_SECONDS)


def ensure_cleanup_thread():
    """Start the background TTL cleaner once (works under Waitress or Gunicorn)."""
    global _cleanup_started
    if _cleanup_started:
        return
    with _cleanup_lock:
        if not _cleanup_started:
            thread = threading.Thread(target=_cleanup_loop, daemon=True, name='OmniSaveCleaner')
            thread.start()
            _cleanup_started = True


def _host_matches(hostname, domain):
    return hostname == domain or hostname.endswith(f'.{domain}')


def detect_platform(url):
    hostname = (urllib.parse.urlparse(url).hostname or '').lower()
    for domains, meta in PLATFORM_RULES:
        if any(_host_matches(hostname, d) for d in domains):
            return dict(meta)
    return {'name': 'Web Media', 'icon': 'globe', 'color': '#6366F1'}


def validate_url(url):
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


def parse_timestamp_seconds(ts_value):
    """Parse HH:MM:SS, MM:SS, or seconds into (float | None, error | None)."""
    if ts_value is None or isinstance(ts_value, bool):
        if isinstance(ts_value, bool):
            return None, 'Invalid timestamp value'
        return None, None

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
    elif len(nums) == 2:
        mins, secs = nums
        if not mins.is_integer() or secs >= 60:
            return None, f'Invalid timestamp format: {ts_str}'
        return mins * 60 + secs, None
    else:
        return nums[0], None


def sanitize_filename(title, fallback='downloaded_media', max_len=60):
    cleaned = CONTROL_CHARS_RE.sub('', str(title or ''))
    cleaned = re.sub(r'[^\w\s-]', '', cleaned).strip()
    cleaned = re.sub(r'[\s_]+', '_', cleaned).strip('._-')
    if not cleaned:
        return fallback
    return cleaned[:max_len].rstrip('._-') or fallback


def format_duration(duration):
    if duration is None or duration < 0:
        return None
    mins, secs = divmod(int(duration), 60)
    hrs, mins = divmod(mins, 60)
    return f'{hrs}:{mins:02d}:{secs:02d}' if hrs > 0 else f'{mins}:{secs:02d}'


def format_views(view_count):
    if view_count is None or view_count < 0:
        return None
    if view_count >= 1_000_000:
        return f'{round(view_count / 1_000_000, 1)}M views'
    if view_count >= 1_000:
        return f'{round(view_count / 1_000, 1)}K views'
    return f'{view_count} views'


def format_size(num_bytes):
    if not num_bytes or num_bytes <= 0:
        return None
    if num_bytes >= 1024 * 1024:
        return f'~{num_bytes / (1024 * 1024):.1f} MB'
    return f'~{max(1, round(num_bytes / 1024))} KB'


def get_yt_dlp_opts():
    opts = {
        'quiet': True,
        'no_warnings': True,
        'noplaylist': True,
        'extract_flat': False,
        'max_filesize': MAX_FILE_SIZE_BYTES,
        'socket_timeout': 30,
        'retries': 3,
        'fragment_retries': 3,
        'user_agent': DEFAULT_USER_AGENT,
    }
    if FFMPEG_AVAILABLE:
        opts['ffmpeg_location'] = (
            os.path.dirname(FFMPEG_PATH) if os.path.isfile(FFMPEG_PATH) else FFMPEG_PATH
        )
    return opts


def locate_downloaded_file(filename_base, preferred_ext=None):
    """Find the final output file matching filename_base, ignoring temp/partial artifacts."""
    candidates = []
    try:
        for entry in os.scandir(DOWNLOAD_DIR):
            if not entry.is_file(follow_symlinks=False):
                continue
            stem, ext = os.path.splitext(entry.name)
            if stem != filename_base:
                continue
            if ext.lower() in IGNORED_EXTENSIONS:
                continue
            candidates.append((entry.path, ext))
    except OSError:
        return None, None

    if not candidates:
        return None, None

    if preferred_ext:
        pref_lower = preferred_ext.lower()
        for path, ext in candidates:
            if ext.lower() == pref_lower:
                return path, ext

    # Fall back to the largest matching file
    candidates.sort(key=lambda item: os.path.getsize(item[0]), reverse=True)
    return candidates[0]


def build_audio_formats():
    return [
        {
            'format_id': 'mp3_320',
            'resolution': 'MP3 Audio (320 kbps — Best)',
            'ext': 'mp3',
            'bitrate': '320',
            'type': 'audio',
            'requires_ffmpeg': True,
            'available': FFMPEG_AVAILABLE,
        },
        {
            'format_id': 'mp3_192',
            'resolution': 'MP3 Audio (192 kbps — Standard)',
            'ext': 'mp3',
            'bitrate': '192',
            'type': 'audio',
            'requires_ffmpeg': True,
            'available': FFMPEG_AVAILABLE,
        },
        {
            'format_id': 'mp3_128',
            'resolution': 'MP3 Audio (128 kbps — Compact)',
            'ext': 'mp3',
            'bitrate': '128',
            'type': 'audio',
            'requires_ffmpeg': True,
            'available': FFMPEG_AVAILABLE,
        },
        {
            'format_id': 'm4a',
            'resolution': 'M4A Original Audio',
            'ext': 'm4a',
            'bitrate': None,
            'type': 'audio',
            'requires_ffmpeg': False,
            'available': True,
        },
    ]


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/healthz')
def healthz():
    """Lightweight liveness probe used by Docker health checks."""
    return jsonify({
        'status': 'ok',
        'yt_dlp': bool(yt_dlp),
        'ffmpeg': FFMPEG_AVAILABLE,
        'download_dir_writable': os.access(DOWNLOAD_DIR, os.W_OK),
    })


@app.route('/api/analyze', methods=['POST'])
def analyze():
    ensure_cleanup_thread()
    data = request.get_json(silent=True) or {}
    url = str(data.get('url', '')).strip()
    logger.info(f'Analyzing requested URL: {url}')

    is_valid, err_msg = validate_url(url)
    if not is_valid:
        logger.warning(f"URL validation failed for '{url}': {err_msg}")
        return jsonify({'error': err_msg}), 400

    if not yt_dlp:
        logger.error('yt-dlp engine unavailable on system')
        return jsonify({'error': 'yt-dlp engine is unavailable on backend'}), 500

    platform = detect_platform(url)

    try:
        ydl_opts = get_yt_dlp_opts()
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        if not info:
            logger.warning(f'Failed to extract info for URL: {url}')
            return jsonify({'error': 'Could not extract media info from this link'}), 400

        title = info.get('title') or 'Media Download'
        logger.info(f"Analyzed media: '{title}' [{platform['name']}]")

        duration = info.get('duration')
        thumbnail = info.get('thumbnail')
        uploader = (
            info.get('uploader')
            or info.get('uploader_id')
            or info.get('channel')
            or 'Unknown Creator'
        )

        images_list = []
        raw_entries = info.get('entries')
        if raw_entries:
            entries = [e for e in raw_entries if isinstance(e, dict)]
            title = info.get('title') or f'Gallery ({len(entries)} items)'
            for entry in entries:
                if entry.get('thumbnail'):
                    images_list.append({
                        'url': entry.get('url') or entry.get('webpage_url'),
                        'thumbnail': entry.get('thumbnail'),
                        'title': entry.get('title') or 'Image item',
                    })

        # Select the best stream for each resolution (preferring muxed audio, MP4, higher bitrate)
        best_by_height = {}
        for f in info.get('formats') or []:
            vcodec = f.get('vcodec')
            height = f.get('height')
            if not isinstance(height, int) or height <= 0 or vcodec == 'none':
                continue

            has_audio = f.get('acodec') not in (None, 'none')
            ext = f.get('ext') or 'mp4'
            filesize = f.get('filesize') or f.get('filesize_approx') or 0
            score = (
                1 if has_audio else 0,
                1 if ext == 'mp4' else 0,
                f.get('tbr') or 0,
                filesize,
            )

            current = best_by_height.get(height)
            if current is None or score > current['score']:
                best_by_height[height] = {
                    'score': score,
                    'format': f,
                    'has_audio': has_audio,
                    'filesize': filesize,
                    'ext': ext,
                }

        formats_list = []
        for height in sorted(best_by_height.keys(), reverse=True):
            chosen = best_by_height[height]
            f = chosen['format']
            quality_label = f'{height}p'
            if height >= 2160:
                quality_label += ' (4K)'
            elif height >= 1440:
                quality_label += ' (2K)'
            elif height >= 1080:
                quality_label += ' (FHD)'

            formats_list.append({
                'format_id': str(f.get('format_id')),
                'resolution': quality_label,
                'height': height,
                'ext': 'mp4' if (FFMPEG_AVAILABLE and not chosen['has_audio']) else chosen['ext'],
                'size': format_size(chosen['filesize']) or 'Direct Stream',
                'note': f.get('format_note') or '',
                'has_audio': chosen['has_audio'],
                'type': 'video',
            })

        if not formats_list:
            formats_list.append({
                'format_id': 'bestvideo+bestaudio/best' if FFMPEG_AVAILABLE else 'best',
                'resolution': 'Best Quality (HD/4K)' if FFMPEG_AVAILABLE else 'Best Available',
                'height': 1080,
                'ext': 'mp4',
                'size': 'Best Available',
                'has_audio': True,
                'type': 'video',
            })

        upload_date = info.get('upload_date')
        formatted_date = (
            f'{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:]}'
            if isinstance(upload_date, str) and len(upload_date) == 8
            else None
        )

        raw_description = info.get('description')
        full_description = (
            raw_description
            if isinstance(raw_description, str) and raw_description.strip()
            else 'No description provided.'
        )

        return jsonify({
            'success': True,
            'url': url,
            'platform': platform,
            'title': title,
            'uploader': uploader,
            'duration': format_duration(duration),
            'duration_seconds': duration,
            'thumbnail': thumbnail,
            'description': full_description,
            'views': format_views(info.get('view_count')),
            'upload_date': formatted_date,
            'video_formats': formats_list,
            'audio_formats': build_audio_formats(),
            'images': images_list,
            'webpage_url': info.get('webpage_url', url),
            'ffmpeg_available': FFMPEG_AVAILABLE,
        })

    except yt_dlp.utils.DownloadError as e:
        logger.warning(f"yt-dlp extraction error for '{url}': {e}")
        return jsonify({'error': f'Could not analyze URL: {str(e)}'}), 400
    except Exception:
        logger.exception(f"Unexpected error analyzing URL '{url}'")
        return jsonify({'error': 'Failed to process URL due to an internal error'}), 500


@app.route('/api/download', methods=['POST'])
def download():
    ensure_cleanup_thread()
    data = request.get_json(silent=True) or {}
    url = str(data.get('url', '')).strip()
    format_id = str(data.get('format_id') or '').strip()
    media_type = str(data.get('type') or 'video').strip().lower()
    requested_bitrate = str(data.get('bitrate') or '').strip()

    is_valid, err_msg = validate_url(url)
    if not is_valid:
        return jsonify({'error': err_msg}), 400

    if not yt_dlp:
        return jsonify({'error': 'yt-dlp engine is unavailable on backend'}), 500

    start_sec, start_err = parse_timestamp_seconds(data.get('start_time'))
    if start_err:
        return jsonify({'error': f'Start time error: {start_err}'}), 400

    end_sec, end_err = parse_timestamp_seconds(data.get('end_time'))
    if end_err:
        return jsonify({'error': f'End time error: {end_err}'}), 400

    if start_sec is not None and end_sec is not None and end_sec <= start_sec:
        return jsonify({'error': 'End time must be greater than start time'}), 400

    is_trimming = start_sec is not None or end_sec is not None
    if is_trimming and not FFMPEG_AVAILABLE:
        return jsonify({'error': 'FFmpeg is required on the server to trim media clips'}), 503

    # Infer audio mode if caller passed an audio preset format_id without setting type='audio'
    if format_id in AUDIO_PRESETS:
        media_type = 'audio'

    filename_base = uuid.uuid4().hex[:12]
    ydl_opts = get_yt_dlp_opts()
    ydl_opts['outtmpl'] = os.path.join(DOWNLOAD_DIR, f'{filename_base}.%(ext)s')

    preferred_ext = None
    selected_bitrate = None

    if media_type == 'audio':
        preset_key = format_id if format_id in AUDIO_PRESETS else 'mp3_320'
        preset = dict(AUDIO_PRESETS[preset_key])

        if preset['codec'] == 'mp3':
            if not FFMPEG_AVAILABLE:
                return jsonify({
                    'error': 'FFmpeg is required on the server for MP3 conversion. '
                             'Install FFmpeg or choose M4A Original Audio.'
                }), 503

            if requested_bitrate in VALID_MP3_BITRATES:
                preset['quality'] = requested_bitrate

            ydl_opts['format'] = 'bestaudio/best'
            ydl_opts['postprocessors'] = [
                {
                    'key': 'FFmpegExtractAudio',
                    'preferredcodec': 'mp3',
                    'preferredquality': preset['quality'],
                },
                {'key': 'FFmpegMetadata', 'add_metadata': True},
            ]
            preferred_ext = '.mp3'
            selected_bitrate = preset['quality']
        else:
            # M4A original audio: prefer native M4A to avoid unnecessary lossy transcoding
            ydl_opts['format'] = 'bestaudio[ext=m4a]/bestaudio/best'
            preferred_ext = '.m4a'
            if FFMPEG_AVAILABLE:
                ydl_opts['postprocessors'] = [
                    {
                        'key': 'FFmpegExtractAudio',
                        'preferredcodec': 'm4a',
                        'preferredquality': '0',
                    },
                    {'key': 'FFmpegMetadata', 'add_metadata': True},
                ]
    else:
        if not format_id or format_id in ('best', 'bestvideo+bestaudio/best'):
            if FFMPEG_AVAILABLE:
                ydl_opts['format'] = 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best'
                ydl_opts['merge_output_format'] = 'mp4'
                preferred_ext = '.mp4'
            else:
                ydl_opts['format'] = 'best[ext=mp4]/best'
        elif ALLOWED_FORMAT_ID_RE.fullmatch(format_id):
            if FFMPEG_AVAILABLE:
                # Download muxed format directly if it has audio; otherwise merge with best audio
                ydl_opts['format'] = (
                    f'{format_id}[acodec!=none]/'
                    f'{format_id}+bestaudio[ext=m4a]/'
                    f'{format_id}+bestaudio/'
                    f'{format_id}/best'
                )
                ydl_opts['merge_output_format'] = 'mp4'
            else:
                ydl_opts['format'] = f'{format_id}/best[ext=mp4]/best'
        else:
            return jsonify({'error': 'Invalid format_id specified'}), 400

    if is_trimming:
        trim_start = start_sec if start_sec is not None else 0.0
        trim_end = end_sec if end_sec is not None else float('inf')

        if hasattr(yt_dlp.utils, 'download_range_func'):
            ydl_opts['download_ranges'] = yt_dlp.utils.download_range_func(
                None, [(trim_start, trim_end)]
            )
        else:
            def download_ranges_callback(info_dict, ydl):
                return [{'start_time': trim_start, 'end_time': trim_end}]
            ydl_opts['download_ranges'] = download_ranges_callback

        # Only force keyframe re-encoding for video cuts
        if media_type != 'audio':
            ydl_opts['force_keyframes_at_cuts'] = True

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)

        if not info:
            _cleanup_job_files(filename_base)
            return jsonify({'error': 'Media extraction returned no data'}), 500

        downloaded_file, ext = locate_downloaded_file(filename_base, preferred_ext=preferred_ext)
        if not downloaded_file or not os.path.isfile(downloaded_file):
            _cleanup_job_files(filename_base)
            return jsonify({'error': 'File was downloaded but output location could not be verified'}), 500

        file_size = os.path.getsize(downloaded_file)
        if file_size > MAX_FILE_SIZE_BYTES:
            _cleanup_job_files(filename_base)
            return jsonify({'error': 'Downloaded file exceeds maximum allowed size limit'}), 413

        # Remove any leftover intermediate files from the same job
        _cleanup_job_files(filename_base, keep_path=downloaded_file)

        clean_title = sanitize_filename(info.get('title'), max_len=45)
        if is_trimming:
            start_lbl = f'{int(start_sec or 0)}s'
            end_lbl = f'{int(end_sec)}s' if end_sec is not None else 'end'
            clean_title = f'{clean_title}_clip_{start_lbl}-{end_lbl}'

        file_id = os.path.basename(downloaded_file)
        final_filename = f'{clean_title}{ext}'

        return jsonify({
            'success': True,
            'file_id': file_id,
            'download_name': final_filename,
            'download_url': f'/api/get_file/{file_id}?name={urllib.parse.quote(final_filename)}',
            'file_size': file_size,
            'file_size_label': format_size(file_size),
            'ext': ext.lstrip('.').lower(),
            'type': media_type,
            'bitrate': selected_bitrate,
        })

    except yt_dlp.utils.DownloadError as e:
        _cleanup_job_files(filename_base)
        logger.warning(f"yt-dlp download failed for '{url}': {e}")
        return jsonify({'error': f'Download failed: {str(e)}'}), 400
    except Exception:
        _cleanup_job_files(filename_base)
        logger.exception(f"Unexpected download error for '{url}'")
        return jsonify({'error': 'Download failed due to an internal error'}), 500


@app.route('/api/get_file/<file_id>', methods=['GET'])
def get_file(file_id):
    safe_filename = os.path.basename(file_id)
    if not FILE_ID_RE.fullmatch(safe_filename):
        return jsonify({'error': 'Invalid file identifier'}), 400

    safe_path = os.path.abspath(os.path.join(DOWNLOAD_DIR, safe_filename))
    try:
        if os.path.commonpath([DOWNLOAD_DIR, safe_path]) != DOWNLOAD_DIR:
            return jsonify({'error': 'Forbidden file access attempt'}), 403
    except ValueError:
        return jsonify({'error': 'Forbidden file access attempt'}), 403

    if not os.path.isfile(safe_path):
        return jsonify({'error': 'File not found or expired'}), 404

    raw_name = request.args.get('name', 'downloaded_media')
    download_name = CONTROL_CHARS_RE.sub('', os.path.basename(raw_name)).strip() or safe_filename

    return send_file(
        safe_path,
        as_attachment=True,
        download_name=download_name,
        conditional=True,
    )


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='OmniSave Downloader Server')
    parser.add_argument(
        '-p', '--port', type=int, default=int(os.environ.get('PORT', 5000)),
        help='Port to run the server on (default: 5000)',
    )
    parser.add_argument(
        '-H', '--host', type=str, default=os.environ.get('HOST', '0.0.0.0'),
        help='Host address to bind to (default: 0.0.0.0)',
    )
    args = parser.parse_args()

    debug_mode = os.environ.get('FLASK_DEBUG', 'False').lower() in ('true', '1')
    ensure_cleanup_thread()

    try:
        from waitress import serve
        threads = int(os.environ.get('WAITRESS_THREADS', 8))
        if ENABLE_LOGGING:
            print(f'Starting Waitress WSGI server on http://{args.host}:{args.port} ({threads} threads)...')
        serve(app, host=args.host, port=args.port, threads=threads, _quiet=not ENABLE_LOGGING)
    except ImportError:
        if ENABLE_LOGGING:
            print(f'Starting Flask server on http://{args.host}:{args.port}...')
        app.run(host=args.host, port=args.port, debug=debug_mode)
