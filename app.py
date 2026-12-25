"""OmniSave entry point - starts the backend server.

Run with:  python app.py
The application itself lives in the backend/ package:
    backend/config.py        env config, constants, logging
    backend/utils.py         URL validation, platform detection, formatting
    backend/cleanup.py       background TTL cleanup + file locating
    backend/ytdlp_service.py yt-dlp options + audio presets
    backend/routes.py        Flask app factory + API routes
"""

import argparse
import os

from backend.cleanup import ensure_cleanup_thread
from backend.config import ENABLE_LOGGING
from backend.routes import create_app

app = create_app()


def main():
    parser = argparse.ArgumentParser(description='OmniSave Downloader Server')
    parser.add_argument(
        '-p', '--port', type=int, default=int(os.environ.get('PORT', 5000)),
        help='Port to run the server on (default: 5000)',
    )
    parser.add_argument(
        '-H', '--host', type=str, default=os.environ.get('HOST', '0.0.0.0'),
        help='Host address to bind to (default: 0.0.0.0)',
    )
    args = parser.parse_args()

    debug_mode = os.environ.get('FLASK_DEBUG', 'False').lower() in ('true', '1')
    ensure_cleanup_thread()

    try:
        from waitress import serve
        threads = int(os.environ.get('WAITRESS_THREADS', 8))
        if ENABLE_LOGGING:
            print(f'Starting Waitress WSGI server on http://{args.host}:{args.port} ({threads} threads)...')
        serve(app, host=args.host, port=args.port, threads=threads, _quiet=not ENABLE_LOGGING)
    except ImportError:
        if ENABLE_LOGGING:
            print(f'Starting Flask server on http://{args.host}:{args.port}...')
        app.run(host=args.host, port=args.port, debug=debug_mode)


if __name__ == '__main__':
    main()
