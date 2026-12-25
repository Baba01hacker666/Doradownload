"""Flask application factory and HTTP routes."""

import os
import urllib.parse
import uuid

from flask import Blueprint, Flask, jsonify, render_template, request, send_file
from flask_cors import CORS

from backend.cleanup import _cleanup_job_files, ensure_cleanup_thread, locate_downloaded_file
from backend.config import (
    ALLOWED_FORMAT_ID_RE,
    AUDIO_PRESETS,
    CONTROL_CHARS_RE,
    DOWNLOAD_DIR,
    FFMPEG_AVAILABLE,
    FILE_ID_RE,
    MAX_FILE_SIZE_BYTES,
    VALID_MP3_BITRATES,
    logger,
    yt_dlp,
)
from backend.utils import (
    detect_platform,
    format_duration,
    format_size,
    format_views,
    parse_timestamp_seconds,
    sanitize_filename,
    validate_url,
)
from backend.ytdlp_service import build_audio_formats, get_yt_dlp_opts

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

bp = Blueprint('omnisave', __name__)


@bp.route('/')
def index():
    return render_template('index.html')


@bp.route('/healthz')
def healthz():
    """Lightweight liveness probe used by Docker health checks."""
    return jsonify({
        'status': 'ok',
        'yt_dlp': bool(yt_dlp),
        'ffmpeg': FFMPEG_AVAILABLE,
        'download_dir_writable': os.access(DOWNLOAD_DIR, os.W_OK),
    })


@bp.route('/api/analyze', methods=['POST'])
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


@bp.route('/api/download', methods=['POST'])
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


@bp.route('/api/get_file/<file_id>', methods=['GET'])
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


def create_app():
    """Build the Flask application with static/template folders at the repo root."""
    app = Flask(
        __name__,
        static_folder=os.path.join(BASE_DIR, 'static'),
        template_folder=os.path.join(BASE_DIR, 'templates'),
    )
    app.config['MAX_CONTENT_LENGTH'] = 1 * 1024 * 1024  # 1 MB max JSON payload

    cors_origins_env = os.environ.get('CORS_ORIGINS', '*').strip()
    cors_origins = (
        [o.strip() for o in cors_origins_env.split(',') if o.strip()]
        if cors_origins_env != '*'
        else '*'
    )
    CORS(app, origins=cors_origins)

    app.register_blueprint(bp)
    return app
