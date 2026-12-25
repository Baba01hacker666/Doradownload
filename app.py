"""OmniSave - Universal media downloader (Flask + yt-dlp).

Endpoints:
    GET  /                  Single-page UI
    GET  /healthz           Liveness probe (Docker HEALTHCHECK)
    POST /api/analyze       Inspect a URL -> formats, audio options, images
    POST /api/download      Download a chosen format (video / audio / clip)
    GET  /api/get_file/<id> Serve a finished download as an attachment
"""

import argparse
import ipaddress
import logging
import mimetypes
import os
import re
import tempfile
import time
import urllib.parse
import uuid

from flask import Flask, jsonify, render_template, request, send_file

# Logging is OFF by default unless ENABLE_LOGGING=true is set.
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
app.config['MAX_CONTENT_LENGTH'] = 1_000_000  # API payloads are tiny JSON bodies

# Overridable so containers can point this at a mounted/persistent volume.
DOWNLOAD_DIR = os.path.abspath(
    os.environ.get('DOWNLOAD_DIR') or os.path.join(tempfile.gettempdir(), 'dora_downloads')
)
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

MAX_FILE_SIZE_BYTES = 500 * 1024 * 1024
CLEANUP_TTL_SECONDS = 2 * 60 * 60  # finished downloads expire after 2 hours
_last_cleanup = 0.0

# yt-dlp format selectors sent by the frontend are plain ids or 'a+b/c' chains.
FORMAT_ID_RE = re.compile(r'^[A-Za-z0-9_\-+/\[\]<>.,=]+$')

# audio_format -> (ffmpeg codec, preferred quality). None quality = codec default.
AUDIO_FORMATS = {
    'mp3': ('mp3', '320'),
    'mp3_128': ('mp3', '128'),
    'm4a': ('m4a', '192'),
    'opus': ('opus', '160'),
    'wav': ('wav', None),
}

USER_AGENT = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
)


def cleanup_old_files(force=False):
    """Delete finished downloads older than CLEANUP_TTL_SECONDS (throttled)."""
    global _last_cleanup
    now = time.time()
    if not force and (now - _last_cleanup) < 60:
        return
    _last_cleanup = now
    try:
        names = os.listdir(DOWNLOAD_DIR)
    except OSError:
        return
    for name in names:
        path = os.path.join(DOWNLOAD_DIR, name)
        try:
            if os.path.isfile(path) and (now - os.path.getmtime(path)) > CLEANUP_TTL_SECONDS:
                os.remove(path)
        except OSError:
            continue


cleanup_old_files(force=True)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def detect_platform(url):
    """Identify the source platform from the URL hostname (suffix match)."""
    host = (urllib.parse.urlparse(url).hostname or '').lower()

    def is_domain(domain):
        return host == domain or host.endswith('.' + domain)

    if is_domain('youtube.com') or is_domain('youtu.be') or is_domain('youtube-nocookie.com'):
        return {'name': 'YouTube', 'icon': 'youtube', 'color': '#FF0000'}
    if is_domain('instagram.com'):
        return {'name': 'Instagram', 'icon': 'instagram', 'color': '#E1306C'}
    if is_domain('tiktok.com'):
        return {'name': 'TikTok', 'icon': 'tiktok', 'color': '#00F2FE'}
    if is_domain('twitter.com') or is_domain('x.com') or is_domain('t.co'):
        return {'name': 'Twitter / X', 'icon': 'twitter', 'color': '#1DA1F2'}
    if is_domain('pinterest.com') or is_domain('pin.it'):
        return {'name': 'Pinterest', 'icon': 'pinterest', 'color': '#E60023'}
    if is_domain('facebook.com') or is_domain('fb.watch') or is_domain('fb.com'):
        return {'name': 'Facebook', 'icon': 'facebook', 'color': '#1877F2'}
    if is_domain('vimeo.com'):
        return {'name': 'Vimeo', 'icon': 'vimeo', 'color': '#1AB7EA'}
    if is_domain('reddit.com') or is_domain('redd.it'):
        return {'name': 'Reddit', 'icon': 'reddit', 'color': '#FF4500'}
    if is_domain('soundcloud.com'):
        return {'name': 'SoundCloud', 'icon': 'soundcloud', 'color': '#FF5500'}
    if is_domain('twitch.tv'):
        return {'name': 'Twitch', 'icon': 'twitch', 'color': '#9146FF'}
    return {'name': 'Web Media', 'icon': 'globe', 'color': '#34D399'}


def validate_url(url):
    """Allow only public http(s) URLs; block SSRF to internal networks."""
    if not url:
        return False, 'URL cannot be empty'
    if len(url) > 2048:
        return False, 'URL is too long'
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ('http', 'https'):
        return False, 'Only HTTP and HTTPS URLs are allowed'
    hostname = (parsed.hostname or '').lower().rstrip('.')
    if not hostname:
        return False, 'URL must include a valid hostname'
    if (
        hostname == 'localhost'
        or hostname.endswith('.local')
        or hostname.endswith('.internal')
        or hostname in ('metadata.google.internal', 'metadata.google')
    ):
        return False, 'Access to local/internal network resources is blocked'
    try:
        ip = ipaddress.ip_address(hostname)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return False, 'Access to local/internal network resources is blocked'
        return True, None
    except ValueError:
        pass
    # Block numeric IP encodings (2130706433, 0x7f000001, 0177.0.0.1, ...).
    if re.fullmatch(r'([0-9]+|0x[0-9a-fA-F]+)(\.([0-9]+|0x[0-9a-fA-F]+))*', hostname):
        return False, 'Access to local/internal network resources is blocked'
    return True, None


def parse_timestamp_seconds(ts_str):
    """Convert 'HH:MM:SS', 'MM:SS', '90' or '90s' to float seconds (None if bad)."""
    if ts_str is None:
        return None
    text = str(ts_str).strip().lower()
    if not text:
        return None
    if text.endswith('s'):
        text = text[:-1].strip()
    if not text:
        return None
    parts = text.split(':')
    try:
        nums = [float(part) for part in parts]
    except ValueError:
        return None
    if len(nums) == 1:
        total = nums[0]
    elif len(nums) == 2:
        total = nums[0] * 60 + nums[1]
    elif len(nums) == 3:
        total = nums[0] * 3600 + nums[1] * 60 + nums[2]
    else:
        return None
    if total < 0:
        return None
    return total


def _format_duration(seconds):
    if not seconds:
        return None
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hours > 0:
        return f'{hours}:{mins:02d}:{secs:02d}'
    return f'{mins}:{secs:02d}'


def _format_views(count):
    if not count:
        return None
    if count >= 1_000_000:
        return f'{round(count / 1_000_000, 1)}M views'
    if count >= 1000:
        return f'{round(count / 1000, 1)}K views'
    return f'{count} views'


def _format_date(yyyymmdd):
    if yyyymmdd and len(yyyymmdd) == 8 and yyyymmdd.isdigit():
        return f'{yyyymmdd[:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:]}'
    return None


def _clean_filename(title):
    cleaned = re.sub(r'[^\w\s-]', '', title or '').strip()
    cleaned = re.sub(r'\s+', '_', cleaned).strip('_')
    return cleaned[:80] or 'downloaded_media'


def _friendly_error(exc):
    """Turn yt-dlp errors into short user-facing messages (details stay in logs)."""
    message = str(exc).strip()
    if yt_dlp is not None and isinstance(exc, yt_dlp.utils.DownloadError):
        message = re.sub(r'^ERROR:\s*', '', message)
        message = message.split('\n')[0].strip()
    if not message:
        message = 'Something went wrong. Please try again.'
    return message[:300]


def get_yt_dlp_opts():
    return {
        'quiet': True,
        'no_warnings': True,
        'noplaylist': True,
        'extract_flat': False,
        'max_filesize': MAX_FILE_SIZE_BYTES,
        'socket_timeout': 30,
        'user_agent': USER_AGENT,
    }


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/healthz')
def healthz():
    """Lightweight liveness probe used by Docker health checks."""
    return jsonify({'status': 'ok', 'yt_dlp': bool(yt_dlp)})


@app.route('/api/analyze', methods=['POST'])
def analyze():
    data = request.get_json(silent=True) or {}
    url = str(data.get('url') or '').strip()
    logger.info('Analyzing requested URL: %s', url)

    is_valid, err_msg = validate_url(url)
    if not is_valid:
        logger.warning("URL validation failed for '%s': %s", url, err_msg)
        return jsonify({'error': err_msg}), 400

    if not yt_dlp:
        logger.error('yt-dlp engine unavailable on system')
        return jsonify({'error': 'yt-dlp engine is unavailable on backend'}), 500

    platform = detect_platform(url)

    try:
        with yt_dlp.YoutubeDL(get_yt_dlp_opts()) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info:
                logger.warning('Failed to extract info for URL: %s', url)
                return jsonify({'error': 'Could not extract media info from this link'}), 400

            title = (info.get('title') or 'Media Download')[:300]
            duration = info.get('duration')
            thumbnail = info.get('thumbnail')
            uploader = (
                info.get('uploader') or info.get('uploader_id')
                or info.get('channel') or 'Unknown Creator'
            )[:120]

            # Gallery / carousel entries (Instagram, Pinterest, ...).
            images_list = []
            entries = info.get('entries')
            if entries:
                entries = list(entries)[:50]
                title = (info.get('title') or f'Gallery ({len(entries)} items)')[:300]
                for entry in entries:
                    if not entry:
                        continue
                    if entry.get('thumbnail'):
                        images_list.append({
                            'url': entry.get('url') or entry.get('webpage_url') or '',
                            'thumbnail': entry.get('thumbnail'),
                            'title': (entry.get('title') or 'Image item')[:120],
                        })
                if not thumbnail and images_list:
                    thumbnail = images_list[0]['thumbnail']

            raw_formats = info.get('formats') or []

            formats_list = []
            seen_resolutions = set()
            has_audio_track = False
            for fmt in raw_formats:
                if fmt.get('acodec') not in (None, 'none'):
                    has_audio_track = True
                if fmt.get('format_note') == 'storyboard' or fmt.get('protocol') == 'mhtml':
                    continue
                height = fmt.get('height')
                format_id = fmt.get('format_id')
                if not height or format_id is None or fmt.get('vcodec') == 'none':
                    continue
                if height in seen_resolutions:
                    continue
                seen_resolutions.add(height)
                quality_label = f'{height}p'
                if height >= 2160:
                    quality_label += ' (4K)'
                elif height >= 1440:
                    quality_label += ' (2K)'
                elif height >= 1080:
                    quality_label += ' (FHD)'
                filesize = fmt.get('filesize') or fmt.get('filesize_approx')
                size_str = f'~{round(filesize / (1024 * 1024), 1)} MB' if filesize else 'Direct Stream'
                formats_list.append({
                    'format_id': str(format_id),
                    'resolution': quality_label,
                    'height': height,
                    'ext': fmt.get('ext', 'mp4'),
                    'size': size_str,
                    'note': fmt.get('format_note', ''),
                    'type': 'video',
                })

            formats_list.sort(key=lambda item: item['height'], reverse=True)
            has_real_video = bool(formats_list)

            # Direct image link with no formats/duration -> single-image result.
            if not has_real_video and not images_list and thumbnail and not has_audio_track and not duration:
                images_list.append({'url': thumbnail, 'thumbnail': thumbnail, 'title': title})

            if has_real_video:
                media_kind = 'video'
            elif images_list:
                media_kind = 'gallery' if len(images_list) > 1 else 'image'
            elif has_audio_track:
                media_kind = 'audio'
            elif not raw_formats:
                media_kind = 'video'
            else:
                media_kind = 'audio'

            # Direct-link fallback (extractor returned no format list at all).
            if not formats_list and media_kind == 'video' and not raw_formats:
                formats_list.append({
                    'format_id': 'bestvideo+bestaudio/best',
                    'resolution': 'Best Quality (HD/4K)',
                    'height': 1080,
                    'ext': 'mp4',
                    'size': 'Best Available',
                    'type': 'video',
                })

            audio_formats = []
            if media_kind in ('video', 'audio'):
                audio_formats = [
                    {'audio_format': 'mp3', 'label': 'MP3 · 320 kbps', 'size': 'Best quality',
                     'format_id': 'bestaudio', 'type': 'audio'},
                    {'audio_format': 'mp3_128', 'label': 'MP3 · 128 kbps', 'size': 'Small file',
                     'format_id': 'bestaudio', 'type': 'audio'},
                    {'audio_format': 'm4a', 'label': 'M4A · 192 kbps', 'size': 'Apple audio',
                     'format_id': 'bestaudio', 'type': 'audio'},
                    {'audio_format': 'opus', 'label': 'Opus · 160 kbps', 'size': 'Modern codec',
                     'format_id': 'bestaudio', 'type': 'audio'},
                    {'audio_format': 'wav', 'label': 'WAV · Lossless', 'size': 'Large file',
                     'format_id': 'bestaudio', 'type': 'audio'},
                ]

            logger.info("Successfully analyzed media title: '%s' [%s]", title, platform['name'])

            return jsonify({
                'success': True,
                'url': url,
                'platform': platform,
                'media_kind': media_kind,
                'title': title,
                'uploader': uploader,
                'duration': _format_duration(duration),
                'duration_seconds': duration,
                'thumbnail': thumbnail,
                'description': (info.get('description') or 'No description provided.')[:5000],
                'views': _format_views(info.get('view_count')),
                'upload_date': _format_date(info.get('upload_date')),
                'video_formats': formats_list,
                'audio_formats': audio_formats,
                'images': images_list,
                'webpage_url': info.get('webpage_url', url),
            })

    except Exception as exc:  # noqa: BLE001 - mapped to a safe client message below
        logger.exception('Analyze failed for URL: %s', url)
        return jsonify({'error': _friendly_error(exc)}), 400


@app.route('/api/download', methods=['POST'])
def download():
    data = request.get_json(silent=True) or {}
    url = str(data.get('url') or '').strip()
    format_id = str(data.get('format_id') or 'best').strip()
    media_type = str(data.get('type') or 'video').strip().lower()
    audio_format = str(data.get('audio_format') or 'mp3').strip().lower()
    start_time_str = data.get('start_time')
    end_time_str = data.get('end_time')

    is_valid, err_msg = validate_url(url)
    if not is_valid:
        return jsonify({'error': err_msg}), 400

    if media_type not in ('video', 'audio'):
        return jsonify({'error': 'Invalid media type. Use "video" or "audio".'}), 400
    if not FORMAT_ID_RE.match(format_id) or len(format_id) > 200:
        return jsonify({'error': 'Invalid format selection.'}), 400
    if media_type == 'audio' and audio_format not in AUDIO_FORMATS:
        return jsonify({'error': 'Unsupported audio format.'}), 400

    # Parse + validate optional clip range.
    start_sec = parse_timestamp_seconds(start_time_str) if start_time_str not in (None, '') else None
    end_sec = parse_timestamp_seconds(end_time_str) if end_time_str not in (None, '') else None
    if start_time_str not in (None, '') and start_sec is None:
        return jsonify({'error': 'Invalid start time. Use HH:MM:SS, MM:SS or seconds.'}), 400
    if end_time_str not in (None, '') and end_sec is None:
        return jsonify({'error': 'Invalid end time. Use HH:MM:SS, MM:SS or seconds.'}), 400
    if start_sec is not None and end_sec is not None and end_sec <= start_sec:
        return jsonify({'error': 'End time must be after start time.'}), 400
    if start_sec == 0 and end_sec is None:
        start_sec = None  # "from 0 to the end" is just a full download

    if not yt_dlp:
        logger.error('yt-dlp engine unavailable on system')
        return jsonify({'error': 'yt-dlp engine is unavailable on backend'}), 500

    cleanup_old_files()
    filename_base = uuid.uuid4().hex[:12]

    ydl_opts = get_yt_dlp_opts()
    ydl_opts['outtmpl'] = os.path.join(DOWNLOAD_DIR, f'{filename_base}.%(ext)s')

    if media_type == 'audio':
        ydl_opts['format'] = 'bestaudio/best'
        codec, quality = AUDIO_FORMATS[audio_format]
        postprocessor = {'key': 'FFmpegExtractAudio', 'preferredcodec': codec}
        if quality is not None:
            postprocessor['preferredquality'] = quality
        ydl_opts['postprocessors'] = [postprocessor]
    else:
        # Plain ids are usually video-only; always pair them with the best audio.
        if '+' not in format_id and '/' not in format_id and format_id != 'best':
            ydl_opts['format'] = f'{format_id}+bestaudio/best'
        else:
            ydl_opts['format'] = format_id
        ydl_opts['merge_output_format'] = 'mp4'

    if start_sec is not None or end_sec is not None:
        def download_ranges_callback(info_dict, ydl):
            cut = {'start_time': start_sec if start_sec is not None else 0}
            if end_sec is not None:
                cut['end_time'] = end_sec
            return [cut]

        ydl_opts['download_ranges'] = download_ranges_callback
        ydl_opts['force_keyframes_at_cuts'] = True

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)

            downloaded_file = None
            requested = info.get('requested_downloads') or []
            if requested and requested[0].get('filepath'):
                downloaded_file = requested[0]['filepath']
            elif info.get('filepath'):
                downloaded_file = info['filepath']
            elif info.get('_filename'):
                downloaded_file = info['_filename']
            if not downloaded_file or not os.path.isfile(downloaded_file):
                downloaded_file = None
                for name in os.listdir(DOWNLOAD_DIR):
                    if name.startswith(filename_base) and not name.endswith(
                        ('.part', '.ytdl', '.temp', '.tmp')
                    ):
                        downloaded_file = os.path.join(DOWNLOAD_DIR, name)
                        break

            if not downloaded_file or not os.path.isfile(downloaded_file):
                logger.error('Download finished but file could not be located for URL: %s', url)
                return jsonify({'error': 'Download completed but the file could not be located.'}), 500

            ext = os.path.splitext(downloaded_file)[1] or '.mp4'
            clean_title = _clean_filename(info.get('title'))
            if start_sec is not None or end_sec is not None:
                clean_title += f'_clip_{int(start_sec or 0)}s-{int(end_sec or 0)}s'
            final_filename = f'{clean_title[:80]}{ext}'
            file_size = os.path.getsize(downloaded_file)

            return jsonify({
                'success': True,
                'file_id': os.path.basename(downloaded_file),
                'download_name': final_filename,
                'download_url': (
                    f"/api/get_file/{os.path.basename(downloaded_file)}"
                    f"?name={urllib.parse.quote(final_filename)}"
                ),
                'file_size_mb': round(file_size / (1024 * 1024), 2),
            })

    except Exception as exc:  # noqa: BLE001 - mapped to a safe client message below
        logger.exception('Download failed for URL: %s', url)
        return jsonify({'error': _friendly_error(exc)}), 400


@app.route('/api/get_file/<file_id>', methods=['GET'])
def get_file(file_id):
    safe_filename = os.path.basename(file_id)
    safe_path = os.path.abspath(os.path.join(DOWNLOAD_DIR, safe_filename))

    if os.path.commonpath([safe_path, DOWNLOAD_DIR]) != DOWNLOAD_DIR:
        return jsonify({'error': 'Forbidden file access attempt'}), 403
    if safe_filename.endswith(('.part', '.ytdl', '.temp', '.tmp')):
        return jsonify({'error': 'File not found or expired'}), 404
    if not os.path.isfile(safe_path):
        return jsonify({'error': 'File not found or expired'}), 404

    download_name = os.path.basename(request.args.get('name') or safe_filename) or safe_filename
    mimetype = mimetypes.guess_type(safe_filename)[0]
    return send_file(
        safe_path,
        as_attachment=True,
        download_name=download_name,
        mimetype=mimetype,
        conditional=True,
    )


@app.errorhandler(404)
def not_found(exc):
    if request.path.startswith('/api/'):
        return jsonify({'error': 'Not found'}), 404
    return exc


@app.errorhandler(405)
def method_not_allowed(exc):
    if request.path.startswith('/api/'):
        return jsonify({'error': 'Method not allowed'}), 405
    return exc


@app.errorhandler(413)
def request_too_large(exc):
    return jsonify({'error': 'Request too large'}), 413


def _default_port():
    try:
        return int(os.environ.get('PORT', 5000))
    except (TypeError, ValueError):
        return 5000


def main():
    parser = argparse.ArgumentParser(description='OmniSave Downloader Server')
    parser.add_argument('-p', '--port', type=int, default=_default_port(),
                        help='Port to run the server on (default: 5000)')
    parser.add_argument('-H', '--host', type=str, default=os.environ.get('HOST', '0.0.0.0'),
                        help='Host address to bind to (default: 0.0.0.0)')
    args = parser.parse_args()

    host, port = args.host, args.port
    debug_mode = os.environ.get('FLASK_DEBUG', 'False').lower() in ('true', '1')

    try:
        from waitress import serve
        if ENABLE_LOGGING:
            print(f'Starting production WSGI server (Waitress) on http://{host}:{port}...')
        serve(app, host=host, port=port)
    except ImportError:
        if ENABLE_LOGGING:
            print(f'Starting Flask server on http://{host}:{port}...')
        app.run(host=host, port=port, debug=debug_mode)


if __name__ == '__main__':
    main()
