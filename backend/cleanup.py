import os
import threading
import time

from backend.config import (
    CLEANUP_INTERVAL_SECONDS,
    DOWNLOAD_DIR,
    FILE_TTL_SECONDS,
    IGNORED_EXTENSIONS,
)

_lock = threading.Lock()
_stop_event = threading.Event()
_cleanup_thread: threading.Thread | None = None


def cleanup_expired_files() -> None:
    """Remove files in DOWNLOAD_DIR older than FILE_TTL_SECONDS (multi-worker safe)."""
    now = time.time()
    try:
        for entry in os.scandir(DOWNLOAD_DIR):
            if not entry.is_file(follow_symlinks=False):
                continue
            try:
                if now - entry.stat(follow_symlinks=False).st_mtime > FILE_TTL_SECONDS:
                    os.remove(entry.path)
            except (FileNotFoundError, OSError):
                pass
    except OSError:
        pass


def cleanup_job_files(filename_base: str, keep_path: str | None = None) -> None:
    """Remove partial or leftover artifacts for a single download job."""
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
                except (FileNotFoundError, OSError):
                    pass
    except OSError:
        pass


def locate_downloaded_file(filename_base: str, preferred_ext: str | None = None) -> tuple[str | None, str | None]:
    """Find the final output file matching filename_base, ignoring temp/partial files."""
    candidates: list[tuple[str, str]] = []
    try:
        for entry in os.scandir(DOWNLOAD_DIR):
            if not entry.is_file(follow_symlinks=False):
                continue
            stem, ext = os.path.splitext(entry.name)
            if stem != filename_base or ext.lower() in IGNORED_EXTENSIONS:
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

    candidates.sort(key=lambda item: os.path.getsize(item[0]), reverse=True)
    return candidates[0]


def _cleanup_loop() -> None:
    while not _stop_event.is_set():
        cleanup_expired_files()
        _stop_event.wait(CLEANUP_INTERVAL_SECONDS)


def start_cleanup_thread() -> None:
    global _cleanup_thread
    with _lock:
        if _cleanup_thread is not None and _cleanup_thread.is_alive():
            return
        _stop_event.clear()
        _cleanup_thread = threading.Thread(
            target=_cleanup_loop,
            daemon=True,
            name='OmniSaveCleaner',
        )
        _cleanup_thread.start()


def stop_cleanup_thread() -> None:
    global _cleanup_thread
    with _lock:
        _stop_event.set()
        thread = _cleanup_thread
        _cleanup_thread = None
    if thread is not None:
        thread.join(timeout=2)
