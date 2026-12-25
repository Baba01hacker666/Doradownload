import os
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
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
from backend.ytdlp_service import (
    ServiceError,
    YTDLP_AVAILABLE,
    analyze_media,
    download_media,
)

templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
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


@router.get('/', response_class=HTMLResponse, include_in_schema=False)
async def index(request: Request):
    return templates.TemplateResponse(request=request, name='index.html')


@router.get('/healthz')
async def healthz():
    """Lightweight liveness probe used by Docker health checks."""
    return {
        'status': 'ok',
        'yt_dlp': YTDLP_AVAILABLE,
        'ffmpeg': FFMPEG_AVAILABLE,
        'download_dir_writable': os.access(DOWNLOAD_DIR, os.W_OK),
    }


@router.post('/api/analyze')
def analyze(payload: AnalyzeRequest):
    # Plain def: FastAPI runs blocking yt-dlp extraction in a worker threadpool
    return analyze_media(payload.url)


@router.post('/api/download')
def download(payload: DownloadRequest):
    # Plain def: FastAPI runs blocking yt-dlp/ffmpeg work in a worker threadpool
    return download_media(
        url=payload.url,
        format_id=payload.format_id,
        media_type=payload.type,
        bitrate=payload.bitrate,
        start_time=payload.start_time,
        end_time=payload.end_time,
    )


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
