"""Background TTL cleanup and downloaded-file location helpers."""

import os
import threading
import time

from backend.config import (
    CLEANUP_INTERVAL_SECONDS,
    DOWNLOAD_DIR,
    FILE_TTL_SECONDS,
    IGNORED_EXTENSIONS,
)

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
