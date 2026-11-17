import os
import re
import uuid
import tempfile
import logging
import urllib.parse
from flask import Flask, request, jsonify, render_template, send_file
from flask_cors import CORS

# Logging is turned OFF by default unless explicitly enabled via ENABLE_LOGGING=true env var
ENABLE_LOGGING = os.environ.get('ENABLE_LOGGING', 'False').lower() in ('true', '1')

log_level = logging.INFO if ENABLE_LOGGING else logging.CRITICAL
logging.basicConfig(
    level=log_level,
    format='[%(asctime)s] %(levelname)s in %(module)s: %(message)s'
)
logger = logging.getLogger('OmniSave')

# Disable Flask default request logger when logging is disabled
if not ENABLE_LOGGING:
    logging.getLogger('werkzeug').setLevel(logging.CRITICAL)
    logging.getLogger('waitress').setLevel(logging.CRITICAL)

try:
    import yt_dlp
except ImportError:
    yt_dlp = None

app = Flask(__name__, static_folder='static', template_folder='templates')
CORS(app)


# Overridable so containers can point this at a mounted/persistent volume
DOWNLOAD_DIR = os.path.abspath(
    os.environ.get('DOWNLOAD_DIR') or os.path.join(tempfile.gettempdir(), 'dora_downloads')
)
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

MAX_FILE_SIZE_BYTES = 500 * 1024 * 1024


def detect_platform(url):
    url_lower = url.lower()
    if 'youtube.com' in url_lower or 'youtu.be' in url_lower:
        return {'name': 'YouTube', 'icon': 'youtube', 'color': '#FF0000'}
    elif 'instagram.com' in url_lower:
        return {'name': 'Instagram', 'icon': 'instagram', 'color': '#E1306C'}
    elif 'tiktok.com' in url_lower:
        return {'name': 'TikTok', 'icon': 'tiktok', 'color': '#00F2FE'}
    elif 'twitter.com' in url_lower or 'x.com' in url_lower:
        return {'name': 'Twitter / X', 'icon': 'twitter', 'color': '#1DA1F2'}
    elif 'pinterest.com' in url_lower or 'pin.it' in url_lower:
        return {'name': 'Pinterest', 'icon': 'pinterest', 'color': '#E60023'}
    elif 'facebook.com' in url_lower or 'fb.watch' in url_lower:
        return {'name': 'Facebook', 'icon': 'facebook', 'color': '#1877F2'}
    elif 'vimeo.com' in url_lower:
        return {'name': 'Vimeo', 'icon': 'vimeo', 'color': '#1AB7EA'}
    elif 'reddit.com' in url_lower:
        return {'name': 'Reddit', 'icon': 'reddit', 'color': '#FF4500'}
    else:
        return {'name': 'Web Media', 'icon': 'globe', 'color': '#6366F1'}

def validate_url(url):
    if not url:
        return False, 'URL cannot be empty'
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ('http', 'https'):
        return False, 'Only HTTP and HTTPS URLs are allowed'
    hostname = (parsed.hostname or '').lower()
    if hostname in ('localhost', '127.0.0.1', '0.0.0.0', '::1') or hostname.startswith('192.168.') or hostname.startswith('10.'):
        return False, 'Access to local/internal network resources is blocked'
    return True, None

def parse_timestamp_seconds(ts_str):
    """Converts HH:MM:SS or MM:SS or seconds to numeric seconds float."""
    if not ts_str:
        return None
    ts_str = str(ts_str).strip()
    parts = ts_str.split(':')
    try:
        if len(parts) == 3:
            return float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
        elif len(parts) == 2:
            return float(parts[0]) * 60 + float(parts[1])
        else:
            return float(parts[0])
    except ValueError:
        return None

def get_yt_dlp_opts():
    return {
        'quiet': True,
        'no_warnings': True,
        'format': 'best',
        'noplaylist': True,
        'extract_flat': False,
        'max_filesize': MAX_FILE_SIZE_BYTES,
        'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    }

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/healthz')
def healthz():
    """Lightweight liveness probe used by Docker health checks."""
    return jsonify({
        'status': 'ok',
        'yt_dlp': bool(yt_dlp),
        'download_dir': DOWNLOAD_DIR,
    })

@app.route('/api/analyze', methods=['POST'])
def analyze():
    data = request.json or {}
    url = data.get('url', '').strip()
    logger.info(f"Analyzing requested URL: {url}")

    is_valid, err_msg = validate_url(url)
    if not is_valid:
        logger.warning(f"URL Validation failed for '{url}': {err_msg}")
        return jsonify({'error': err_msg}), 400

    if not yt_dlp:
        logger.error("yt-dlp engine unavailable on system")
        return jsonify({'error': 'yt-dlp engine is unavailable on backend'}), 500

    platform = detect_platform(url)

    try:
        ydl_opts = get_yt_dlp_opts()
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            
            if not info:
                logger.warning(f"Failed to extract info for URL: {url}")
                return jsonify({'error': 'Could not extract media info from this link'}), 400

            title = info.get('title') or 'Media Download'
            logger.info(f"Successfully analyzed media title: '{title}' [{platform['name']}]")

            duration = info.get('duration')
            thumbnail = info.get('thumbnail')
            uploader = info.get('uploader') or info.get('uploader_id') or info.get('channel') or 'Unknown Creator'
            description = info.get('description', '')[:150]

            formats_list = []
            audio_formats = []
            images_list = []

            if 'entries' in info and info['entries']:
                entries = [e for e in info['entries'] if e]
                title = info.get('title') or f"Gallery ({len(entries)} items)"
                for entry in entries:
                    if entry.get('thumbnail'):
                        images_list.append({
                            'url': entry.get('url') or entry.get('webpage_url'),
                            'thumbnail': entry.get('thumbnail'),
                            'title': entry.get('title') or 'Image item'
                        })

            raw_formats = info.get('formats') or []
            
            seen_resolutions = set()
            for f in raw_formats:
                vcodec = f.get('vcodec', '')
                height = f.get('height')
                ext = f.get('ext', 'mp4')
                filesize = f.get('filesize') or f.get('filesize_approx')

                if height and height not in seen_resolutions and vcodec != 'none':
                    seen_resolutions.add(height)
                    quality_label = f"{height}p"
                    if height >= 2160:
                        quality_label += " (4K)"
                    elif height >= 1440:
                        quality_label += " (2K)"
                    elif height >= 1080:
                        quality_label += " (FHD)"

                    size_str = f"~{round(filesize / (1024*1024), 1)} MB" if filesize else "Direct Stream"

                    formats_list.append({
                        'format_id': str(f.get('format_id')),
                        'resolution': quality_label,
                        'height': height,
                        'ext': ext,
                        'size': size_str,
                        'note': f.get('format_note', ''),
                        'type': 'video'
                    })

            formats_list.sort(key=lambda x: x['height'], reverse=True)

            if not formats_list:
                formats_list.append({
                    'format_id': 'bestvideo+bestaudio/best',
                    'resolution': 'Best Quality (HD/4K)',
                    'height': 1080,
                    'ext': 'mp4',
                    'size': 'Best Available',
                    'type': 'video'
                })

            audio_formats.append({
                'format_id': 'bestaudio',
                'resolution': 'MP3 Audio (High Quality 320kbps)',
                'ext': 'mp3',
                'type': 'audio'
            })
            audio_formats.append({
                'format_id': 'm4a',
                'resolution': 'M4A Original Audio',
                'ext': 'm4a',
                'type': 'audio'
            })

            duration_str = None
            if duration:
                mins, secs = divmod(int(duration), 60)
                hrs, mins = divmod(mins, 60)
                if hrs > 0:
                    duration_str = f"{hrs}:{mins:02d}:{secs:02d}"
                else:
                    duration_str = f"{mins}:{secs:02d}"

            view_count = info.get('view_count')
            upload_date = info.get('upload_date')
            formatted_date = None
            if upload_date and len(upload_date) == 8:
                formatted_date = f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:]}"

            view_count_str = None
            if view_count:
                if view_count >= 1000000:
                    view_count_str = f"{round(view_count/1000000, 1)}M views"
                elif view_count >= 1000:
                    view_count_str = f"{round(view_count/1000, 1)}K views"
                else:
                    view_count_str = f"{view_count} views"

            full_description = info.get('description', '') or 'No description provided.'

            return jsonify({
                'success': True,
                'url': url,
                'platform': platform,
                'title': title,
                'uploader': uploader,
                'duration': duration_str,
                'duration_seconds': duration,
                'thumbnail': thumbnail,
                'description': full_description,
                'views': view_count_str,
                'upload_date': formatted_date,
                'video_formats': formats_list,
                'audio_formats': audio_formats,
                'images': images_list,
                'webpage_url': info.get('webpage_url', url)
            })

    except Exception as e:
        return jsonify({'error': f'Failed to process URL: {str(e)}'}), 500

@app.route('/api/download', methods=['POST'])
def download():
    data = request.json or {}
    url = data.get('url', '').strip()
    format_id = data.get('format_id', 'best')
    media_type = data.get('type', 'video')
    
    start_time_str = data.get('start_time')
    end_time_str = data.get('end_time')

    is_valid, err_msg = validate_url(url)
    if not is_valid:
        return jsonify({'error': err_msg}), 400

    filename_base = str(uuid.uuid4())[:8]

    # Parse trimming timestamps
    start_sec = parse_timestamp_seconds(start_time_str)
    end_sec = parse_timestamp_seconds(end_time_str)

    ydl_opts = {
        'format': 'bestaudio/best' if media_type == 'audio' else (format_id if format_id else 'best'),
        'outtmpl': os.path.join(DOWNLOAD_DIR, f'{filename_base}.%(ext)s'),
        'max_filesize': MAX_FILE_SIZE_BYTES,
        'quiet': True
    }

    # Add range cutting directly inside yt-dlp downloader engine (downloads ONLY specified slice)
    if start_sec is not None or end_sec is not None:
        def download_ranges_callback(info_dict, ydl):
            return [{
                'start_time': start_sec if start_sec is not None else 0,
                'end_time': end_sec if end_sec is not None else float('inf')
            }]
        ydl_opts['download_ranges'] = download_ranges_callback
        ydl_opts['force_keyframes_at_cuts'] = True

    if media_type == 'audio':
        ydl_opts['postprocessors'] = [{
            'key': 'FFmpegExtractAudio',
            'preferredcodec': 'mp3',
            'preferredquality': '320',
        }]

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            title = info.get('title', 'downloaded_media')
            
            clean_title = re.sub(r'[^\w\s-]', '', title).strip().replace(' ', '_')
            if not clean_title:
                clean_title = "downloaded_media"

            if start_sec is not None or end_sec is not None:
                clean_title += f"_clip_{int(start_sec or 0)}s-{int(end_sec or 0)}s"

            downloaded_file = None
            for file in os.listdir(DOWNLOAD_DIR):
                if file.startswith(filename_base):
                    downloaded_file = os.path.join(DOWNLOAD_DIR, file)
                    ext = os.path.splitext(file)[1]
                    break

            if downloaded_file and os.path.exists(downloaded_file):
                final_filename = f"{clean_title[:45]}{ext}"
                return jsonify({
                    'success': True,
                    'file_id': os.path.basename(downloaded_file),
                    'download_name': final_filename,
                    'download_url': f"/api/get_file/{os.path.basename(downloaded_file)}?name={urllib.parse.quote(final_filename)}"
                })
            else:
                return jsonify({'error': 'File segment was downloaded but location could not be verified'}), 500

    except Exception as e:
        return jsonify({'error': f'Download failed: {str(e)}'}), 500

@app.route('/api/get_file/<file_id>', methods=['GET'])
def get_file(file_id):
    safe_filename = os.path.basename(file_id)
    safe_path = os.path.abspath(os.path.join(DOWNLOAD_DIR, safe_filename))

    if not safe_path.startswith(DOWNLOAD_DIR):
        return jsonify({'error': 'Forbidden file access attempt'}), 403

    download_name = os.path.basename(request.args.get('name', 'downloaded_media'))

    if os.path.exists(safe_path):
        return send_file(
            safe_path,
            as_attachment=True,
            download_name=download_name
        )
    return jsonify({'error': 'File not found or expired'}), 404

if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description="OmniSave Downloader Server")
    parser.add_argument('-p', '--port', type=int, default=int(os.environ.get('PORT', 5000)), help="Port to run the server on (default: 5000)")
    parser.add_argument('-H', '--host', type=str, default=os.environ.get('HOST', '0.0.0.0'), help="Host address to bind to (default: 0.0.0.0)")
    args = parser.parse_args()

    port = args.port
    host = args.host
    debug_mode = os.environ.get('FLASK_DEBUG', 'False').lower() in ('true', '1')
    
    try:
        from waitress import serve
        if ENABLE_LOGGING:
            print(f"Starting production WSGI server (Waitress) on http://{host}:{port}...")
        serve(app, host=host, port=port, _quiet=not ENABLE_LOGGING)
    except ImportError:
        if ENABLE_LOGGING:
            print(f"Starting Flask server on http://{host}:{port}...")
        app.run(host=host, port=port, debug=debug_mode)



