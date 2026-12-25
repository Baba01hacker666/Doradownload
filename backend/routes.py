import asyncio
import os
import time
from collections.abc import AsyncIterable
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field, field_validator

from backend.cleanup import start_cleanup_thread, stop_cleanup_thread
from backend.config import (
    CONTROL_CHARS_RE,
    CORS_ORIGINS,
    DOWNLOAD_DIR,
    FFMPEG_AVAILABLE,
    FILE_ID_RE,
    MAX_CONTENT_LENGTH,
    STATIC_DIR,
    TEMPLATE_DIR,
)
from backend.jobs import (
    JOB_ID_RE,
    create_job,
    get_job,
    shutdown_jobs,
    start_download_job,
)
from backend.ytdlp_service import (
    ServiceError,
    YTDLP_AVAILABLE,
    analyze_media,
    download_media,
    execute_download,
    validate_download_request,
)

templates = Jinja2Templates(directory=str(TEMPLATE_DIR))


def static_url(path: str) -> str:
    clean_path = path.lstrip('/')
    file_path = STATIC_DIR / clean_path
    try:
        version = int(file_path.stat().st_mtime)
    except OSError:
        version = 0
    return f'/static/{clean_path}?v={version}'


templates.env.globals['static_url'] = static_url

router = APIRouter()


class AnalyzeRequest(BaseModel):
    url: str = Field(..., max_length=2048)

    @field_validator('url', mode='before')
    @classmethod
    def normalize_url(cls, value):
        return '' if value is None else str(value).strip()


class DownloadRequest(BaseModel):
    url: str = Field(..., max_length=2048)
    format_id: str | None = Field(default=None, max_length=128)
    type: Literal['video', 'audio'] = 'video'
    bitrate: Literal['128', '192', '256', '320'] | None = None
    start_time: str | int | float | None = None
    end_time: str | int | float | None = None

    @field_validator('url', mode='before')
    @classmethod
    def normalize_url(cls, value):
        return '' if value is None else str(value).strip()

    @field_validator('type', mode='before')
    @classmethod
    def normalize_type(cls, value):
        if value is None or str(value).strip() == '':
            return 'video'
        return str(value).strip().lower()

    @field_validator('format_id', 'bitrate', mode='before')
    @classmethod
    def empty_str_to_none(cls, value):
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @field_validator('start_time', 'end_time', mode='before')
    @classmethod
    def empty_time_to_none(cls, value):
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value


def _require_job(job_id: str) -> str:
    if not JOB_ID_RE.fullmatch(job_id) or get_job(job_id) is None:
        raise HTTPException(status_code=404, detail='Download job not found or expired')
    return job_id


@router.get('/', response_class=HTMLResponse, include_in_schema=False)
async def index(request: Request):
    return templates.TemplateResponse(request=request, name='index.html')


@router.get('/healthz')
async def healthz():
    return {
        'status': 'ok',
        'yt_dlp': YTDLP_AVAILABLE,
        'ffmpeg': FFMPEG_AVAILABLE,
        'download_dir_writable': os.access(DOWNLOAD_DIR, os.W_OK),
    }


@router.post('/api/analyze')
def analyze(payload: AnalyzeRequest):
    return analyze_media(payload.url)


@router.post('/api/download')
def download(payload: DownloadRequest):
    return download_media(
        url=payload.url,
        format_id=payload.format_id,
        media_type=payload.type,
        bitrate=payload.bitrate,
        start_time=payload.start_time,
        end_time=payload.end_time,
    )


@router.post('/api/download/start', status_code=202)
def download_start(payload: DownloadRequest):
    params = validate_download_request(
        url=payload.url,
        format_id=payload.format_id,
        media_type=payload.type,
        bitrate=payload.bitrate,
        start_time=payload.start_time,
        end_time=payload.end_time,
    )

    initial_stage = (
        'Trimming clip via FFmpeg...'
        if params['is_trimming']
        else (
            'Preparing audio extraction...'
            if params['media_type'] == 'audio'
            else 'Starting download...'
        )
    )
    job_id = create_job(initial_stage=initial_stage, indeterminate=True)

    start_download_job(
        job_id,
        lambda on_progress: execute_download(params, progress_callback=on_progress),
        error_types=(ServiceError,),
    )

    return {
        'success': True,
        'job_id': job_id,
        'stream_url': f'/api/download/events/{job_id}',
        'status_url': f'/api/download/status/{job_id}',
    }


@router.get('/api/download/status/{job_id}')
async def download_status(job_id: str = Depends(_require_job)):
    snapshot = get_job(job_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail='Download job not found or expired')
    return snapshot


@router.get('/api/download/events/{job_id}', response_class=EventSourceResponse)
async def download_events(
    request: Request,
    job_id: str = Depends(_require_job),
) -> AsyncIterable[ServerSentEvent]:
    last_seq = -1
    last_emit = time.monotonic()

    while True:
        if await request.is_disconnected():
            break

        snapshot = get_job(job_id)
        if snapshot is None:
            yield ServerSentEvent(event='failed', data={'error': 'Download job expired'})
            break

        if snapshot['seq'] != last_seq:
            last_seq = snapshot['seq']
            last_emit = time.monotonic()
            status = snapshot['status']
            if status == 'completed':
                yield ServerSentEvent(event='complete', data=snapshot)
                break
            if status == 'error':
                yield ServerSentEvent(event='failed', data=snapshot)
                break
            yield ServerSentEvent(event='progress', data=snapshot)
        elif (time.monotonic() - last_emit) >= 12.0:
            last_emit = time.monotonic()
            yield ServerSentEvent(comment='keepalive')

        await asyncio.sleep(0.25)


@router.get('/api/get_file/{file_id}')
async def get_file(
    file_id: str,
    name: str = Query(default='downloaded_media', max_length=200),
):
    safe_filename = os.path.basename(file_id)
    if not FILE_ID_RE.fullmatch(safe_filename):
        raise HTTPException(status_code=400, detail='Invalid file identifier')

    safe_path = os.path.abspath(os.path.join(DOWNLOAD_DIR, safe_filename))
    try:
        if os.path.commonpath([DOWNLOAD_DIR, safe_path]) != DOWNLOAD_DIR:
            raise HTTPException(status_code=403, detail='Forbidden file access attempt')
    except ValueError as exc:
        raise HTTPException(status_code=403, detail='Forbidden file access attempt') from exc

    if not os.path.isfile(safe_path):
        raise HTTPException(status_code=404, detail='File not found or expired')

    download_name = CONTROL_CHARS_RE.sub('', os.path.basename(name)).strip() or safe_filename
    return FileResponse(
        path=safe_path,
        filename=download_name,
        content_disposition_type='attachment',
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    start_cleanup_thread()
    try:
        yield
    finally:
        shutdown_jobs()
        stop_cleanup_thread()


def create_app() -> FastAPI:
    application = FastAPI(title='OmniSave API', lifespan=lifespan)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_credentials=False,
        allow_methods=['GET', 'POST', 'OPTIONS'],
        allow_headers=['*'],
    )

    @application.middleware('http')
    async def limit_request_size(request: Request, call_next):
        content_length = request.headers.get('content-length')
        if content_length:
            try:
                if int(content_length) > MAX_CONTENT_LENGTH:
                    return JSONResponse(
                        status_code=413,
                        content={'error': 'Request payload too large'},
                    )
            except ValueError:
                return JSONResponse(
                    status_code=400,
                    content={'error': 'Invalid Content-Length header'},
                )
        return await call_next(request)

    @application.exception_handler(ServiceError)
    async def service_error_handler(request: Request, exc: ServiceError):
        return JSONResponse(status_code=exc.status_code, content={'error': exc.message})

    @application.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        return JSONResponse(status_code=exc.status_code, content={'error': str(exc.detail)})

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        errors = exc.errors()
        first = errors[0] if errors else {}
        field = '.'.join(str(loc) for loc in first.get('loc', []) if loc != 'body')
        message = first.get('msg', 'Invalid request payload')
        return JSONResponse(
            status_code=422,
            content={'error': f'{field}: {message}' if field else message},
        )

    if STATIC_DIR.is_dir():
        application.mount('/static', StaticFiles(directory=str(STATIC_DIR)), name='static')

    application.include_router(router)
    return application
