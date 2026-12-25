"""yt-dlp option building and audio preset listings."""

import os

from backend.config import (
    DEFAULT_USER_AGENT,
    FFMPEG_AVAILABLE,
    FFMPEG_PATH,
    MAX_FILE_SIZE_BYTES,
)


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
