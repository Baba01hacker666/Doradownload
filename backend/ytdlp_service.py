import math
import os
import time
import urllib.parse
import uuid
from typing import Any, Callable

from backend.cleanup import cleanup_job_files, locate_downloaded_file
from backend.config import (
    ALLOWED_FORMAT_ID_RE,
    AUDIO_PRESETS,
    DEFAULT_USER_AGENT,
    DOWNLOAD_DIR,
    FFMPEG_AVAILABLE,
    FFMPEG_PATH,
    MAX_FILE_SIZE_BYTES,
    VALID_MP3_BITRATES,
    logger,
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

try:
    import yt_dlp
    YTDLP_DOWNLOAD_ERROR: tuple[type[BaseException], ...] = (yt_dlp.utils.DownloadError,)
except ImportError:
    yt_dlp = None
    YTDLP_DOWNLOAD_ERROR = ()

YTDLP_AVAILABLE = bool(yt_dlp)


class ServiceError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _safe_num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or num < 0:
        return None
    return num


def get_yt_dlp_opts() -> dict:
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
    if FFMPEG_AVAILABLE and FFMPEG_PATH:
        opts['ffmpeg_location'] = (
            os.path.dirname(FFMPEG_PATH) if os.path.isfile(FFMPEG_PATH) else FFMPEG_PATH
        )
    return opts


def build_audio_formats() -> list[dict]:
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


def analyze_media(url: str) -> dict:
    url = url.strip()
    is_valid, err_msg = validate_url(url)
    if not is_valid:
        logger.warning(f"URL validation failed for '{url}': {err_msg}")
        raise ServiceError(err_msg or 'Invalid URL', status_code=400)

    if not yt_dlp:
        logger.error('yt-dlp engine unavailable on system')
        raise ServiceError('yt-dlp engine is unavailable on backend', status_code=500)

    platform = detect_platform(url)
    logger.info(f'Analyzing URL: {url}')

    try:
        with yt_dlp.YoutubeDL(get_yt_dlp_opts()) as ydl:
            info = ydl.extract_info(url, download=False)
    except YTDLP_DOWNLOAD_ERROR as exc:
        logger.warning(f"yt-dlp extraction error for '{url}': {exc}")
        raise ServiceError(f'Could not analyze URL: {exc}', status_code=400) from exc
    except Exception as exc:
        logger.exception(f"Unexpected error analyzing URL '{url}'")
        raise ServiceError('Failed to process URL due to an internal error', status_code=500) from exc

    if not info:
        raise ServiceError('Could not extract media info from this link', status_code=400)

    title = info.get('title') or 'Media Download'
    duration = info.get('duration')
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

    best_by_height: dict[int, dict] = {}
    for fmt in info.get('formats') or []:
        height = fmt.get('height')
        if not isinstance(height, int) or height <= 0 or fmt.get('vcodec') == 'none':
            continue

        has_audio = fmt.get('acodec') not in (None, 'none')
        ext = fmt.get('ext') or 'mp4'
        filesize = fmt.get('filesize') or fmt.get('filesize_approx') or 0
        score = (
            1 if has_audio else 0,
            1 if ext == 'mp4' else 0,
            fmt.get('tbr') or 0,
            filesize,
        )

        current = best_by_height.get(height)
        if current is None or score > current['score']:
            best_by_height[height] = {
                'score': score,
                'format': fmt,
                'has_audio': has_audio,
                'filesize': filesize,
                'ext': ext,
            }

    formats_list = []
    for height in sorted(best_by_height.keys(), reverse=True):
        chosen = best_by_height[height]
        fmt = chosen['format']
        label = f'{height}p'
        if height >= 2160:
            label += ' (4K)'
        elif height >= 1440:
            label += ' (2K)'
        elif height >= 1080:
            label += ' (FHD)'

        formats_list.append({
            'format_id': str(fmt.get('format_id')),
            'resolution': label,
            'height': height,
            'ext': 'mp4' if (FFMPEG_AVAILABLE and not chosen['has_audio']) else chosen['ext'],
            'size': format_size(chosen['filesize']) or 'Direct Stream',
            'note': fmt.get('format_note') or '',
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

    raw_desc = info.get('description')
    full_description = (
        raw_desc if isinstance(raw_desc, str) and raw_desc.strip() else 'No description provided.'
    )

    return {
        'success': True,
        'url': url,
        'platform': platform,
        'title': title,
        'uploader': uploader,
        'duration': format_duration(duration),
        'duration_seconds': duration,
        'thumbnail': info.get('thumbnail'),
        'description': full_description,
        'views': format_views(info.get('view_count')),
        'upload_date': formatted_date,
        'video_formats': formats_list,
        'audio_formats': build_audio_formats(),
        'images': images_list,
        'webpage_url': info.get('webpage_url', url),
        'ffmpeg_available': FFMPEG_AVAILABLE,
    }


def validate_download_request(
    url: str,
    format_id: str | None = None,
    media_type: str = 'video',
    bitrate: str | None = None,
    start_time: str | int | float | None = None,
    end_time: str | int | float | None = None,
) -> dict[str, Any]:
    url = url.strip()
    format_id = (format_id or '').strip()
    media_type = (media_type or 'video').strip().lower()
    requested_bitrate = (bitrate or '').strip()

    is_valid, err_msg = validate_url(url)
    if not is_valid:
        raise ServiceError(err_msg or 'Invalid URL', status_code=400)

    if not yt_dlp:
        raise ServiceError('yt-dlp engine is unavailable on backend', status_code=500)

    start_sec, start_err = parse_timestamp_seconds(start_time)
    if start_err:
        raise ServiceError(f'Start time error: {start_err}', status_code=400)

    end_sec, end_err = parse_timestamp_seconds(end_time)
    if end_err:
        raise ServiceError(f'End time error: {end_err}', status_code=400)

    if start_sec is not None and end_sec is not None and end_sec <= start_sec:
        raise ServiceError('End time must be greater than start time', status_code=400)

    is_trimming = start_sec is not None or end_sec is not None
    if is_trimming and not FFMPEG_AVAILABLE:
        raise ServiceError('FFmpeg is required on the server to trim media clips', status_code=503)

    if format_id in AUDIO_PRESETS:
        media_type = 'audio'

    selected_codec: str | None = None
    selected_bitrate: str | None = None

    if media_type == 'audio':
        preset_key = format_id if format_id in AUDIO_PRESETS else 'mp3_320'
        preset = dict(AUDIO_PRESETS[preset_key])
        selected_codec = preset['codec']

        if selected_codec == 'mp3':
            if not FFMPEG_AVAILABLE:
                raise ServiceError(
                    'FFmpeg is required on the server for MP3 conversion. '
                    'Install FFmpeg or choose M4A Original Audio.',
                    status_code=503,
                )
            selected_bitrate = (
                requested_bitrate if requested_bitrate in VALID_MP3_BITRATES else preset['quality']
            )
    else:
        if format_id and format_id not in ('best', 'bestvideo+bestaudio/best'):
            if not ALLOWED_FORMAT_ID_RE.fullmatch(format_id):
                raise ServiceError('Invalid format_id specified', status_code=400)

    return {
        'url': url,
        'format_id': format_id,
        'media_type': media_type,
        'selected_codec': selected_codec,
        'selected_bitrate': selected_bitrate,
        'start_sec': start_sec,
        'end_sec': end_sec,
        'is_trimming': is_trimming,
    }


def execute_download(
    params: dict[str, Any],
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
) -> dict:
    url = params['url']
    format_id = params['format_id']
    media_type = params['media_type']
    selected_codec = params['selected_codec']
    selected_bitrate = params['selected_bitrate']
    start_sec = params['start_sec']
    end_sec = params['end_sec']
    is_trimming = params['is_trimming']

    filename_base = uuid.uuid4().hex[:12]
    ydl_opts = get_yt_dlp_opts()
    ydl_opts['outtmpl'] = os.path.join(DOWNLOAD_DIR, f'{filename_base}.%(ext)s')

    preferred_ext: str | None = None

    if media_type == 'audio':
        if selected_codec == 'mp3':
            ydl_opts['format'] = 'bestaudio/best'
            ydl_opts['postprocessors'] = [
                {
                    'key': 'FFmpegExtractAudio',
                    'preferredcodec': 'mp3',
                    'preferredquality': selected_bitrate or '320',
                },
                {'key': 'FFmpegMetadata', 'add_metadata': True},
            ]
            preferred_ext = '.mp3'
        else:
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
        else:
            if FFMPEG_AVAILABLE:
                ydl_opts['format'] = (
                    f'{format_id}[acodec!=none]/'
                    f'{format_id}+bestaudio[ext=m4a]/'
                    f'{format_id}+bestaudio/'
                    f'{format_id}/best'
                )
                ydl_opts['merge_output_format'] = 'mp4'
            else:
                ydl_opts['format'] = f'{format_id}/best[ext=mp4]/best'

    if is_trimming:
        trim_start = start_sec if start_sec is not None else 0.0
        trim_end = end_sec if end_sec is not None else float('inf')

        if hasattr(yt_dlp.utils, 'download_range_func'):
            ydl_opts['download_ranges'] = yt_dlp.utils.download_range_func(
                None, [(trim_start, trim_end)]
            )
        else:
            ydl_opts['download_ranges'] = lambda info_dict, ydl: [
                {'start_time': trim_start, 'end_time': trim_end}
            ]

        if media_type != 'audio':
            ydl_opts['force_keyframes_at_cuts'] = True

    if progress_callback is not None:
        stream_state = {'index': 0, 'last_emit': 0.0}

        def _emit(payload: dict[str, Any], force: bool = False) -> None:
            now = time.monotonic()
            if not force and (now - stream_state['last_emit']) < 0.25:
                return
            stream_state['last_emit'] = now
            try:
                progress_callback(payload)
            except Exception:
                pass

        initial_stage = (
            'Trimming clip via FFmpeg...'
            if is_trimming
            else (
                f'Fetching audio for MP3 ({selected_bitrate or "320"} kbps)...'
                if media_type == 'audio' and selected_codec == 'mp3'
                else ('Fetching M4A audio...' if media_type == 'audio' else 'Starting stream download...')
            )
        )
        _emit(
            {
                'status': 'processing' if is_trimming else 'downloading',
                'stage': initial_stage,
                'percent': None,
                'indeterminate': True,
                'downloaded_bytes': None,
                'total_bytes': None,
                'speed': None,
                'eta': None,
            },
            force=True,
        )

        def _progress_hook(d: dict[str, Any]) -> None:
            status = d.get('status')
            if status == 'downloading':
                if is_trimming:
                    return
                downloaded = _safe_num(d.get('downloaded_bytes'))
                total = _safe_num(d.get('total_bytes')) or _safe_num(d.get('total_bytes_estimate'))
                speed = _safe_num(d.get('speed'))
                eta = _safe_num(d.get('eta'))

                percent: float | None = None
                if total and total > 0 and downloaded is not None:
                    percent = round(min(100.0, max(0.0, (downloaded / total) * 100.0)), 1)
                else:
                    frag_idx = _safe_num(d.get('fragment_index'))
                    frag_cnt = _safe_num(d.get('fragment_count'))
                    if frag_idx and frag_cnt and frag_cnt > 0:
                        percent = round(min(100.0, max(0.0, (frag_idx / frag_cnt) * 100.0)), 1)

                info_dict = d.get('info_dict') or {}
                if media_type == 'audio':
                    stage = 'Downloading audio stream...'
                elif info_dict.get('vcodec') == 'none' or stream_state['index'] >= 1:
                    stage = 'Downloading audio track...'
                else:
                    stage = 'Downloading video stream...'

                _emit({
                    'status': 'downloading',
                    'stage': stage,
                    'percent': percent,
                    'indeterminate': percent is None,
                    'downloaded_bytes': downloaded,
                    'total_bytes': total,
                    'speed': speed,
                    'eta': int(eta) if eta is not None else None,
                })
            elif status == 'finished':
                stream_state['index'] += 1
                final_bytes = _safe_num(d.get('downloaded_bytes')) or _safe_num(d.get('total_bytes'))
                _emit(
                    {
                        'status': 'processing',
                        'stage': 'Stream downloaded, preparing next step...',
                        'percent': 100.0,
                        'indeterminate': False,
                        'downloaded_bytes': final_bytes,
                        'total_bytes': final_bytes,
                        'speed': None,
                        'eta': 0,
                    },
                    force=True,
                )

        def _postprocessor_hook(d: dict[str, Any]) -> None:
            status = d.get('status')
            pp_name = str(d.get('postprocessor') or '')
            if status in ('started', 'processing'):
                if 'ExtractAudio' in pp_name:
                    stage = (
                        f'Converting to MP3 ({selected_bitrate or "320"} kbps)...'
                        if selected_codec == 'mp3'
                        else 'Extracting M4A audio...'
                    )
                elif 'Merger' in pp_name:
                    stage = 'Merging video and audio...'
                elif 'Metadata' in pp_name:
                    stage = 'Embedding metadata tags...'
                else:
                    stage = 'Processing media with FFmpeg...'
                _emit(
                    {
                        'status': 'processing',
                        'stage': stage,
                        'percent': None,
                        'indeterminate': True,
                        'speed': None,
                        'eta': None,
                    },
                    force=True,
                )
            elif status == 'finished':
                _emit(
                    {
                        'status': 'processing',
                        'stage': 'Finalizing output...',
                        'percent': None,
                        'indeterminate': True,
                        'speed': None,
                        'eta': None,
                    },
                    force=True,
                )

        ydl_opts['progress_hooks'] = [_progress_hook]
        ydl_opts['postprocessor_hooks'] = [_postprocessor_hook]

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except YTDLP_DOWNLOAD_ERROR as exc:
        cleanup_job_files(filename_base)
        logger.warning(f"yt-dlp download failed for '{url}': {exc}")
        raise ServiceError(f'Download failed: {exc}', status_code=400) from exc
    except Exception as exc:
        cleanup_job_files(filename_base)
        logger.exception(f"Unexpected download error for '{url}'")
        raise ServiceError('Download failed due to an internal error', status_code=500) from exc

    if not info:
        cleanup_job_files(filename_base)
        raise ServiceError('Media extraction returned no data', status_code=500)

    downloaded_file, ext = locate_downloaded_file(filename_base, preferred_ext=preferred_ext)
    if not downloaded_file or not ext or not os.path.isfile(downloaded_file):
        cleanup_job_files(filename_base)
        raise ServiceError('File was downloaded but output location could not be verified', status_code=500)

    file_size = os.path.getsize(downloaded_file)
    if file_size > MAX_FILE_SIZE_BYTES:
        cleanup_job_files(filename_base)
        raise ServiceError('Downloaded file exceeds maximum allowed size limit', status_code=413)

    cleanup_job_files(filename_base, keep_path=downloaded_file)

    clean_title = sanitize_filename(info.get('title'), max_len=45)
    if is_trimming:
        start_lbl = f'{int(start_sec or 0)}s'
        end_lbl = f'{int(end_sec)}s' if end_sec is not None else 'end'
        clean_title = f'{clean_title}_clip_{start_lbl}-{end_lbl}'

    file_id = os.path.basename(downloaded_file)
    final_filename = f'{clean_title}{ext}'

    return {
        'success': True,
        'file_id': file_id,
        'download_name': final_filename,
        'download_url': f'/api/get_file/{file_id}?name={urllib.parse.quote(final_filename)}',
        'file_size': file_size,
        'file_size_label': format_size(file_size),
        'ext': ext.lstrip('.').lower(),
        'type': media_type,
        'bitrate': selected_bitrate,
    }


def download_media(
    url: str,
    format_id: str | None = None,
    media_type: str = 'video',
    bitrate: str | None = None,
    start_time: str | int | float | None = None,
    end_time: str | int | float | None = None,
) -> dict:
    params = validate_download_request(
        url=url,
        format_id=format_id,
        media_type=media_type,
        bitrate=bitrate,
        start_time=start_time,
        end_time=end_time,
    )
    return execute_download(params)
