import os
import re
import uuid
import tempfile
import urllib.parse
from flask import Flask, request, jsonify, render_template, send_file, Response
from flask_cors import CORS

try:
    import yt_dlp
except ImportError:
    yt_dlp = None

app = Flask(__name__, static_folder='static', template_folder='templates')
CORS(app)

# Restrict download directory to system temp folder
DOWNLOAD_DIR = os.path.abspath(os.path.join(tempfile.gettempdir(), 'dora_downloads'))
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

# Maximum allowed file size for downloads (e.g., 500MB)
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
    # Block internal local network SSRF attempts
    hostname = (parsed.hostname or '').lower()
    if hostname in ('localhost', '127.0.0.1', '0.0.0.0', '::1') or hostname.startswith('192.168.') or hostname.startswith('10.'):
        return False, 'Access to local/internal network resources is blocked'
    return True, None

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

@app.route('/api/analyze', methods=['POST'])
def analyze():
    data = request.json or {}
    url = data.get('url', '').strip()

    is_valid, err_msg = validate_url(url)
    if not is_valid:
        return jsonify({'error': err_msg}), 400

    if not yt_dlp:
        return jsonify({'error': 'yt-dlp engine is unavailable on backend'}), 500

    platform = detect_platform(url)

    try:
        ydl_opts = get_yt_dlp_opts()
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            
            if not info:
                return jsonify({'error': 'Could not extract media info from this link'}), 400

            title = info.get('title') or 'Media Download'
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
                formats_list.append({
                    'format_id': 'worst',
                    'resolution': 'Data Saver (360p/480p)',
                    'height': 360,
                    'ext': 'mp4',
                    'size': 'Standard Quality',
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

            return jsonify({
                'success': True,
                'url': url,
                'platform': platform,
                'title': title,
                'uploader': uploader,
                'duration': duration_str,
                'thumbnail': thumbnail,
                'description': description,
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

    is_valid, err_msg = validate_url(url)
    if not is_valid:
        return jsonify({'error': err_msg}), 400

    filename_base = str(uuid.uuid4())[:8]

    if media_type == 'audio':
        ydl_opts = {
            'format': 'bestaudio/best',
            'outtmpl': os.path.join(DOWNLOAD_DIR, f'{filename_base}.%(ext)s'),
            'postprocessors': [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': '320',
            }],
            'max_filesize': MAX_FILE_SIZE_BYTES,
            'quiet': True
        }
    else:
        ydl_opts = {
            'format': format_id if format_id else 'best',
            'outtmpl': os.path.join(DOWNLOAD_DIR, f'{filename_base}.%(ext)s'),
            'max_filesize': MAX_FILE_SIZE_BYTES,
            'quiet': True
        }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            title = info.get('title', 'downloaded_media')
            
            # Clean title for filename to prevent header injection or unsafe characters
            clean_title = re.sub(r'[^\w\s-]', '', title).strip().replace(' ', '_')
            if not clean_title:
                clean_title = "downloaded_media"

            downloaded_file = None
            for file in os.listdir(DOWNLOAD_DIR):
                if file.startswith(filename_base):
                    downloaded_file = os.path.join(DOWNLOAD_DIR, file)
                    ext = os.path.splitext(file)[1]
                    break

            if downloaded_file and os.path.exists(downloaded_file):
                final_filename = f"{clean_title[:40]}{ext}"
                return jsonify({
                    'success': True,
                    'file_id': os.path.basename(downloaded_file),
                    'download_name': final_filename,
                    'download_url': f"/api/get_file/{os.path.basename(downloaded_file)}?name={urllib.parse.quote(final_filename)}"
                })
            else:
                return jsonify({'error': 'File was downloaded but location could not be verified'}), 500

    except Exception as e:
        return jsonify({'error': f'Download failed: {str(e)}'}), 500

@app.route('/api/get_file/<file_id>', methods=['GET'])
def get_file(file_id):
    # Strict Path Traversal Protection
    safe_filename = os.path.basename(file_id)
    safe_path = os.path.abspath(os.path.join(DOWNLOAD_DIR, safe_filename))

    # Enforce that the canonical path stays strictly inside DOWNLOAD_DIR
    if not safe_path.startswith(DOWNLOAD_DIR):
        return jsonify({'error': 'Forbidden file access attempt'}), 403

    download_name = request.args.get('name', 'downloaded_media')
    # Sanitize download name parameter
    download_name = os.path.basename(download_name)

    if os.path.exists(safe_path):
        return send_file(
            safe_path,
            as_attachment=True,
            download_name=download_name
        )
    return jsonify({'error': 'File not found or expired'}), 404

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
