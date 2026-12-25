# 🚀 OmniSave - Universal Media Downloader

A modern, high-performance, and fully responsive Web Application that lets users download videos, reels, photos, audio, and thumbnails from **YouTube, Instagram, TikTok, Twitter/X, Pinterest, Facebook**, and 1,000+ other websites.

![OmniSave Downloader](https://img.shields.io/badge/Python-Flask-blue?style=for-the-badge&logo=python)
![Engine](https://img.shields.io/badge/Engine-yt--dlp-red?style=for-the-badge)
![UI](https://img.shields.io/badge/UI-Dark%20Emerald%20Glass-green?style=for-the-badge)

---

## ✨ Features

- 📹 **Multi-Platform Video Downloader**: Download videos and shorts from YouTube, Instagram Reels, TikTok, Twitter/X, Pinterest, Facebook, and more.
- 🚫 **No Watermarks**: Download TikTok videos and Instagram Reels clean without watermarks.
- 🎵 **MP3 & Audio Extractor**: Turn any video into MP3 320kbps, MP3 128kbps, M4A, Opus, or lossless WAV audio with one click.
- 📺 **Multiple Resolutions**: Choose between 4K (2160p), 2K (1440p), 1080p Full HD, 720p, 480p, or data saver options.
- 🖼️ **Thumbnail & Image Gallery Saver**: Download high-res cover photos and image carousels.
- ✂️ **Smart Segment Trimmer**: Cut and download only the clip you want (start/end timestamps).
- 🎨 **Dark Emerald Glass UI**: Clean dark interface with auto-scaling responsive design for desktop, tablets, and mobile devices.
- 📋 **Quick Clipboard Integration**: One-click paste detection for fast URL parsing.
- 🧹 **Auto Cleanup**: Finished downloads expire after 2 hours so the server never fills up.

---

## 🛠️ Technology Stack

- **Backend**: Python 3, Flask, `yt-dlp`, Waitress
- **Frontend**: HTML5, Vanilla CSS3 (Custom Glass UI, CSS Variables, Fluid `clamp()` units), JavaScript (Fetch API, Async/Await)
- **Icons**: FontAwesome 6

---

## 🚀 Getting Started Locally

### Prerequisites
- Python 3.10+
- `ffmpeg` installed on system (for audio conversions and format multiplexing)

### Installation

1. **Clone the repository**:
   ```bash
   git clone https://github.com/Baba01hacker666/Doradownload.git
   cd Doradownload
   ```

2. **Set up a Python Virtual Environment**:
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   ```

3. **Install Dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

4. **Run the Application**:
   ```bash
   python app.py
   ```

5. **Open in Browser**:
   Navigate to `http://localhost:5000`

---

## 🐳 Running with Docker

No local Python or `ffmpeg` install needed — the image ships both and runs as an unprivileged user.

**Docker Compose (recommended):**

```bash
docker compose up -d --build
# open http://localhost:5000
docker compose logs -f      # only useful with ENABLE_LOGGING=true
```

**Plain Docker:**

```bash
docker build -t omnisave .
docker run -d --name omnisave -p 5000:5000 \
  -v omnisave-downloads:/downloads \
  -e ENABLE_LOGGING=false \
  omnisave
```

**Configuration (environment variables):**

| Variable         | Default            | Description                                             |
| ---------------- | ------------------ | ------------------------------------------------------- |
| `PORT`           | `5000`             | Port the server listens on                              |
| `HOST`           | `0.0.0.0`          | Bind address                                            |
| `DOWNLOAD_DIR`   | `/downloads`       | Where temporary media is written (mount a volume here)  |
| `ENABLE_LOGGING` | `false`            | Turn on request/download logging to stdout              |
| `FLASK_DEBUG`    | `false`            | Debug mode (only when waitress is unavailable)          |

The container exposes `GET /healthz` for liveness checks, and Docker's built-in
`HEALTHCHECK` polls it every 30 seconds.

---

## 📁 Project Structure

```
Doradownload/
├── app.py                # Flask server API & yt-dlp downloader core
├── Dockerfile            # Production image (ffmpeg + non-root + healthcheck)
├── docker-compose.yml    # One-command local deployment with a downloads volume
├── .dockerignore         # Keeps the build context small
├── README.md             # Project documentation
├── .gitignore            # Git exclusion rules
├── static/
│   ├── css/
│   │   └── style.css     # Responsive dark emerald glass styling
│   └── js/
│       └── main.js       # Dynamic UI logic, API fetch & paste handlers
└── templates/
    └── index.html        # Single Page Application HTML layout
```

---

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
