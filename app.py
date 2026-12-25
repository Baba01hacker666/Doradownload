import argparse
import os

import uvicorn

from backend.config import ENABLE_LOGGING
from backend.routes import create_app

app = create_app()


def main() -> None:
    parser = argparse.ArgumentParser(description='OmniSave FastAPI Downloader Server')
    parser.add_argument(
        '-p', '--port',
        type=int,
        default=int(os.environ.get('PORT', '5000')),
        help='Port to run the server on (default: 5000)',
    )
    parser.add_argument(
        '-H', '--host',
        type=str,
        default=os.environ.get('HOST', '0.0.0.0'),
        help='Host address to bind to (default: 0.0.0.0)',
    )
    parser.add_argument(
        '--workers',
        type=int,
        default=int(os.environ.get('UVICORN_WORKERS', '1')),
        help='Number of worker processes (default: 1)',
    )
    parser.add_argument(
        '--reload',
        action='store_true',
        default=os.environ.get('RELOAD', 'False').lower() in ('true', '1'),
        help='Enable auto-reload for local development',
    )
    args = parser.parse_args()

    # Uvicorn requires the import string when reload or multiple workers are enabled
    target = 'app:app' if (args.reload or args.workers > 1) else app
    uvicorn.run(
        target,
        host=args.host,
        port=args.port,
        workers=1 if args.reload else max(1, args.workers),
        reload=args.reload,
        access_log=ENABLE_LOGGING,
        log_level='info' if ENABLE_LOGGING else 'critical',
    )


if __name__ == '__main__':
    main()
