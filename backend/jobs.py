import concurrent.futures
import os
import re
import threading
import time
import uuid
from typing import Any, Callable

JOB_ID_RE = re.compile(r'^[0-9a-f]{16}$')
MAX_CONCURRENT_DOWNLOADS = max(1, int(os.environ.get('MAX_CONCURRENT_DOWNLOADS', '3')))
JOB_TTL_SECONDS = max(60, int(os.environ.get('JOB_TTL_SECONDS', '600')))
MAX_STORED_JOBS = 200

_lock = threading.Lock()
_jobs: dict[str, dict[str, Any]] = {}
_executor: concurrent.futures.ThreadPoolExecutor | None = None


def _get_executor() -> concurrent.futures.ThreadPoolExecutor:
    global _executor
    with _lock:
        if _executor is None:
            _executor = concurrent.futures.ThreadPoolExecutor(
                max_workers=MAX_CONCURRENT_DOWNLOADS,
                thread_name_prefix='OmniSaveJob',
            )
        return _executor


def _prune_locked(now: float) -> None:
    expired = [
        jid for jid, job in _jobs.items()
        if job['status'] in ('completed', 'error') and (now - job['updated_at']) > JOB_TTL_SECONDS
    ]
    for jid in expired:
        _jobs.pop(jid, None)

    if len(_jobs) >= MAX_STORED_JOBS:
        terminal = sorted(
            (job for job in _jobs.values() if job['status'] in ('completed', 'error')),
            key=lambda j: j['updated_at'],
        )
        while len(_jobs) >= MAX_STORED_JOBS and terminal:
            oldest = terminal.pop(0)
            _jobs.pop(oldest['job_id'], None)


def create_job(initial_stage: str = 'Queued...', indeterminate: bool = True) -> str:
    now = time.time()
    job_id = uuid.uuid4().hex[:16]
    with _lock:
        _prune_locked(now)
        _jobs[job_id] = {
            'job_id': job_id,
            'status': 'queued',
            'stage': initial_stage,
            'percent': None,
            'indeterminate': indeterminate,
            'downloaded_bytes': None,
            'total_bytes': None,
            'speed': None,
            'eta': None,
            'result': None,
            'error': None,
            'seq': 0,
            'created_at': now,
            'updated_at': now,
        }
    return job_id


def update_job(job_id: str, **fields: Any) -> None:
    now = time.time()
    with _lock:
        job = _jobs.get(job_id)
        if job is None:
            return
        job.update(fields)
        job['seq'] += 1
        job['updated_at'] = now


def get_job(job_id: str) -> dict[str, Any] | None:
    now = time.time()
    with _lock:
        _prune_locked(now)
        job = _jobs.get(job_id)
        if job is None:
            return None
        snapshot = dict(job)
        if isinstance(job.get('result'), dict):
            snapshot['result'] = dict(job['result'])
        return snapshot


def start_download_job(
    job_id: str,
    runner: Callable[[Callable[[dict[str, Any]], None]], dict[str, Any]],
    error_types: tuple[type[BaseException], ...] = (),
) -> None:
    def _task() -> None:
        try:
            result = runner(lambda payload: update_job(job_id, **payload))
        except error_types as exc:
            message = getattr(exc, 'message', None) or str(exc) or 'Download failed'
            update_job(
                job_id,
                status='error',
                stage='Download failed',
                error=message,
                indeterminate=False,
                speed=None,
                eta=None,
            )
        except Exception:
            update_job(
                job_id,
                status='error',
                stage='Download failed',
                error='Download failed due to an internal error',
                indeterminate=False,
                speed=None,
                eta=None,
            )
        else:
            update_job(
                job_id,
                status='completed',
                stage='Ready',
                percent=100.0,
                indeterminate=False,
                speed=None,
                eta=0,
                result=result,
            )

    _get_executor().submit(_task)


def shutdown_jobs() -> None:
    global _executor
    with _lock:
        executor = _executor
        _executor = None
    if executor is not None:
        executor.shutdown(wait=False, cancel_futures=True)
