// OmniSave Frontend JavaScript (with SSE live progress + polling fallback)

let currentAnalysisData = null;
let isDownloading = false;
let progressHideTimer = null;
let activeEventSource = null;
let activePollTimer = null;

const PLATFORM_ICON_MAP = {
    youtube: 'fa-brands fa-youtube',
    instagram: 'fa-brands fa-instagram',
    tiktok: 'fa-brands fa-tiktok',
    twitter: 'fa-brands fa-twitter',
    pinterest: 'fa-brands fa-pinterest',
    facebook: 'fa-brands fa-facebook',
    vimeo: 'fa-brands fa-vimeo',
    reddit: 'fa-brands fa-reddit',
    soundcloud: 'fa-brands fa-soundcloud',
    globe: 'fa-solid fa-globe',
};

const HOST_RULES = [
    { domains: ['youtube.com', 'youtu.be'], icon: 'fa-brands fa-youtube', color: '#FF0000' },
    { domains: ['instagram.com'], icon: 'fa-brands fa-instagram', color: '#E1306C' },
    { domains: ['tiktok.com'], icon: 'fa-brands fa-tiktok', color: '#F2F4F7' },
    { domains: ['twitter.com', 'x.com'], icon: 'fa-brands fa-twitter', color: '#1DA1F2' },
    { domains: ['pinterest.com', 'pin.it'], icon: 'fa-brands fa-pinterest', color: '#E60023' },
    { domains: ['facebook.com', 'fb.watch'], icon: 'fa-brands fa-facebook', color: '#1877F2' },
    { domains: ['vimeo.com'], icon: 'fa-brands fa-vimeo', color: '#1AB7EA' },
    { domains: ['reddit.com', 'redd.it'], icon: 'fa-brands fa-reddit', color: '#FF4500' },
    { domains: ['soundcloud.com'], icon: 'fa-brands fa-soundcloud', color: '#FF5500' },
];

document.addEventListener('DOMContentLoaded', () => {
    const form = document.getElementById('downloadForm');
    const mediaUrlInput = document.getElementById('mediaUrl');
    const clearBtn = document.getElementById('clearBtn');
    const pasteBtn = document.getElementById('pasteBtn');
    const pasteHeaderBtn = document.getElementById('pasteHeaderBtn');
    const trimmerToggle = document.getElementById('trimmerToggle');
    const clearTrimBtn = document.getElementById('clearTrimBtn');

    form.addEventListener('submit', (event) => {
        event.preventDefault();
        analyzeUrl();
    });

    mediaUrlInput.addEventListener('input', () => {
        const val = mediaUrlInput.value.trim();
        clearBtn.hidden = val === '';
        if (val) {
            detectInputPlatform(val);
        } else {
            resetPlatformIcon();
        }
    });

    clearBtn.addEventListener('click', () => {
        mediaUrlInput.value = '';
        clearBtn.hidden = true;
        resetPlatformIcon();
        hideError();
        mediaUrlInput.focus();
    });

    const handlePaste = async () => {
        try {
            if (!navigator.clipboard || !navigator.clipboard.readText) {
                throw new Error('Clipboard API unavailable');
            }
            const text = (await navigator.clipboard.readText()).trim();
            if (!text) return;
            mediaUrlInput.value = text;
            clearBtn.hidden = false;
            detectInputPlatform(text);
            analyzeUrl();
        } catch {
            showError('Clipboard access blocked by the browser. Paste the link manually with Ctrl+V.');
            mediaUrlInput.focus();
        }
    };

    pasteBtn?.addEventListener('click', handlePaste);
    pasteHeaderBtn?.addEventListener('click', handlePaste);

    trimmerToggle?.addEventListener('click', toggleTrimmer);
    clearTrimBtn?.addEventListener('click', () => {
        document.getElementById('trimStart').value = '';
        document.getElementById('trimEnd').value = '';
    });

    document.querySelectorAll('.tab-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
            switchTab(btn.dataset.tab);
        });
    });
});

function safeHttpUrl(rawUrl) {
    if (!rawUrl || typeof rawUrl !== 'string') return null;
    try {
        const parsed = new URL(rawUrl, window.location.origin);
        if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
            return parsed.href;
        }
    } catch {
        return null;
    }
    return null;
}

function formatBytes(bytes) {
    if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return null;
    if (bytes >= 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
    if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
    return `${Math.round(bytes)} B`;
}

function formatEta(seconds) {
    if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds < 0) return null;
    const total = Math.round(seconds);
    const hrs = Math.floor(total / 3600);
    const mins = Math.floor((total % 3600) / 60);
    const secs = total % 60;
    if (hrs > 0) return `${hrs}h ${String(mins).padStart(2, '0')}m`;
    if (mins > 0) return `${mins}m ${String(secs).padStart(2, '0')}s`;
    return `${secs}s`;
}

function hostMatches(hostname, domain) {
    return hostname === domain || hostname.endsWith(`.${domain}`);
}

function detectInputPlatform(rawUrl) {
    const iconContainer = document.getElementById('platformDetectIcon');
    let hostname = '';
    try {
        hostname = new URL(rawUrl).hostname.toLowerCase();
    } catch {
        resetPlatformIcon();
        return;
    }

    const match = HOST_RULES.find((rule) => rule.domains.some((d) => hostMatches(hostname, d)));
    if (!match) {
        resetPlatformIcon();
        return;
    }

    const icon = document.createElement('i');
    icon.className = match.icon;
    icon.style.color = match.color;
    iconContainer.replaceChildren(icon);
}

function resetPlatformIcon() {
    const icon = document.createElement('i');
    icon.className = 'fa-solid fa-link';
    document.getElementById('platformDetectIcon').replaceChildren(icon);
}

function showError(message) {
    document.getElementById('errorText').textContent = message;
    document.getElementById('errorBox').hidden = false;
}

function hideError() {
    document.getElementById('errorBox').hidden = true;
}

function toggleTrimmer() {
    const body = document.getElementById('trimmerBody');
    const toggle = document.getElementById('trimmerToggle');
    const willOpen = body.hidden;
    body.hidden = !willOpen;
    toggle.setAttribute('aria-expanded', String(willOpen));
}

function switchTab(tabName) {
    document.querySelectorAll('.tab-btn').forEach((btn) => {
        const active = btn.dataset.tab === tabName;
        btn.classList.toggle('active', active);
        btn.setAttribute('aria-selected', String(active));
    });

    document.querySelectorAll('.tab-content').forEach((panel) => {
        panel.classList.toggle('active', panel.id === `tab-${tabName}`);
    });
}

function createMetaTag(text, extraClass = '') {
    const span = document.createElement('span');
    span.className = extraClass ? `meta-tag ${extraClass}` : 'meta-tag';
    span.textContent = text;
    return span;
}

function setDownloadButtonsDisabled(disabled) {
    document.querySelectorAll('.btn-dl-item').forEach((btn) => {
        btn.disabled = disabled || btn.dataset.unavailable === 'true';
    });
}

function stopProgressTracking() {
    if (activeEventSource) {
        activeEventSource.close();
        activeEventSource = null;
    }
    if (activePollTimer) {
        clearTimeout(activePollTimer);
        activePollTimer = null;
    }
}

async function analyzeUrl() {
    const url = document.getElementById('mediaUrl').value.trim();
    if (!url) {
        showError('Paste a valid http:// or https:// media link.');
        return;
    }

    const loaderBox = document.getElementById('loaderBox');
    const resultCard = document.getElementById('resultCard');
    const fetchBtn = document.getElementById('fetchBtn');

    hideError();
    resultCard.hidden = true;
    loaderBox.hidden = false;
    fetchBtn.disabled = true;

    try {
        const response = await fetch('/api/analyze', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url }),
        });

        let data = {};
        try {
            data = await response.json();
        } catch {
            data = {};
        }

        if (!response.ok || data.error) {
            showError(data.error || `Failed to analyze link (HTTP ${response.status}).`);
            return;
        }

        currentAnalysisData = data;
        renderResult(data);
    } catch {
        showError('Network error while contacting the server. Check that OmniSave is running.');
    } finally {
        loaderBox.hidden = true;
        fetchBtn.disabled = false;
    }
}

function renderResult(data) {
    const resultCard = document.getElementById('resultCard');
    const resPlatformTag = document.getElementById('resPlatformTag');
    const resDuration = document.getElementById('resDuration');
    const ffmpegBadge = document.getElementById('ffmpegBadge');
    const previewBox = document.getElementById('mediaPreviewBox');
    const resThumbnail = document.getElementById('resThumbnail');
    const resTitle = document.getElementById('resTitle');
    const resAuthor = document.getElementById('resAuthor');

    const pf = data.platform || { name: 'Web Media', icon: 'globe', color: '#98A2B3' };
    const pfIcon = document.createElement('i');
    pfIcon.className = PLATFORM_ICON_MAP[pf.icon] || PLATFORM_ICON_MAP.globe;
    pfIcon.style.color = pf.color || '#98A2B3';
    resPlatformTag.replaceChildren(pfIcon, document.createTextNode(` ${pf.name}`));

    ffmpegBadge.hidden = data.ffmpeg_available !== false;

    if (data.duration) {
        const clockIcon = document.createElement('i');
        clockIcon.className = 'fa-regular fa-clock';
        resDuration.replaceChildren(clockIcon, document.createTextNode(` ${data.duration}`));
        resDuration.hidden = false;
    } else {
        resDuration.hidden = true;
    }

    const thumbUrl = safeHttpUrl(data.thumbnail);
    if (thumbUrl) {
        resThumbnail.src = thumbUrl;
        previewBox.hidden = false;
    } else {
        resThumbnail.removeAttribute('src');
        previewBox.hidden = true;
    }

    resTitle.textContent = data.title || 'Media Download';
    const userIcon = document.createElement('i');
    userIcon.className = 'fa-solid fa-user';
    const authorSpan = document.createElement('span');
    authorSpan.textContent = data.uploader || 'Unknown Creator';
    resAuthor.replaceChildren(userIcon, authorSpan);

    document.getElementById('trimStart').value = '';
    document.getElementById('trimEnd').value = '';

    const videoList = document.getElementById('videoFormatsList');
    videoList.replaceChildren();
    (data.video_formats || []).forEach((fmt) => {
        const row = document.createElement('div');
        row.className = 'format-item';

        const info = document.createElement('div');
        info.className = 'format-info';

        const resTag = document.createElement('span');
        resTag.className = 'res-tag';
        resTag.textContent = fmt.resolution || 'Video';
        info.appendChild(resTag);

        if (fmt.ext) info.appendChild(createMetaTag(fmt.ext));
        if (fmt.size) info.appendChild(createMetaTag(fmt.size));
        if (fmt.has_audio === false && data.ffmpeg_available === false) {
            info.appendChild(createMetaTag('no audio', 'is-warn'));
        }

        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'btn btn-primary btn-dl-item';
        const dlIcon = document.createElement('i');
        dlIcon.className = 'fa-solid fa-download';
        btn.append(dlIcon, document.createTextNode(' Download'));
        btn.addEventListener('click', () => triggerDownload(fmt.format_id, 'video', null));

        row.append(info, btn);
        videoList.appendChild(row);
    });

    const audioList = document.getElementById('audioFormatsList');
    audioList.replaceChildren();
    (data.audio_formats || []).forEach((fmt) => {
        const unavailable = fmt.available === false;
        const row = document.createElement('div');
        row.className = unavailable ? 'format-item is-disabled' : 'format-item';

        const info = document.createElement('div');
        info.className = 'format-info';

        const resTag = document.createElement('span');
        resTag.className = 'res-tag';
        resTag.textContent = fmt.resolution || (fmt.ext || 'audio').toUpperCase();
        info.appendChild(resTag);

        if (fmt.ext) info.appendChild(createMetaTag(fmt.ext));
        if (fmt.bitrate) {
            info.appendChild(createMetaTag(`${fmt.bitrate} kbps`));
        } else if (fmt.ext === 'm4a') {
            info.appendChild(createMetaTag('original'));
        }
        if (unavailable) info.appendChild(createMetaTag('needs ffmpeg', 'is-warn'));

        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'btn btn-secondary btn-dl-item';
        btn.dataset.unavailable = String(unavailable);
        btn.disabled = unavailable;

        const icon = document.createElement('i');
        icon.className = 'fa-solid fa-music';
        const label = unavailable ? 'Unavailable' : (fmt.ext === 'mp3' ? 'Save MP3' : 'Save M4A');
        btn.append(icon, document.createTextNode(` ${label}`));
        btn.addEventListener('click', () => triggerDownload(fmt.format_id, 'audio', fmt.bitrate || null));

        row.append(info, btn);
        audioList.appendChild(row);
    });

    const eyeIcon = document.createElement('i');
    eyeIcon.className = 'fa-solid fa-eye';
    document.getElementById('infoViews').replaceChildren(
        eyeIcon,
        document.createTextNode(` ${data.views || 'Views N/A'}`),
    );

    const calIcon = document.createElement('i');
    calIcon.className = 'fa-regular fa-calendar';
    document.getElementById('infoDate').replaceChildren(
        calIcon,
        document.createTextNode(` ${data.upload_date || 'Date N/A'}`),
    );

    document.getElementById('infoDescription').textContent =
        data.description || 'No description provided.';

    const images = Array.isArray(data.images) ? data.images : [];
    const imagesTabBtn = document.getElementById('imagesTabBtn');
    const imagesList = document.getElementById('imagesList');
    imagesList.replaceChildren();

    if (images.length > 0) {
        document.getElementById('imgCount').textContent = String(images.length);
        imagesTabBtn.hidden = false;

        images.forEach((imgItem, idx) => {
            const safeThumb = safeHttpUrl(imgItem.thumbnail);
            const safeTarget = safeHttpUrl(imgItem.url) || safeThumb;
            if (!safeThumb || !safeTarget) return;

            const card = document.createElement('a');
            card.className = 'image-card';
            card.href = safeTarget;
            card.target = '_blank';
            card.rel = 'noopener noreferrer';

            const img = document.createElement('img');
            img.src = safeThumb;
            img.alt = imgItem.title || `Image ${idx + 1}`;
            img.loading = 'lazy';

            const cap = document.createElement('span');
            cap.className = 'image-card-caption';
            cap.textContent = imgItem.title || `Image ${idx + 1}`;

            card.append(img, cap);
            imagesList.appendChild(card);
        });
    } else {
        imagesTabBtn.hidden = true;
    }

    switchTab('video');
    resultCard.hidden = false;
    resultCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

function getProgressEls() {
    return {
        box: document.getElementById('progressBox'),
        statusText: document.getElementById('progressStatusText'),
        percentText: document.getElementById('progressPercent'),
        fill: document.getElementById('progressFill'),
        stats: document.getElementById('progressStats'),
        footer: document.getElementById('progressFooter'),
        manualLink: document.getElementById('manualDownloadLink'),
    };
}

function renderProgress(snapshot) {
    const els = getProgressEls();
    els.statusText.textContent = snapshot.stage || 'Processing...';

    const hasPercent = typeof snapshot.percent === 'number' && Number.isFinite(snapshot.percent);
    if (snapshot.indeterminate || !hasPercent) {
        els.fill.classList.add('is-indeterminate');
        els.fill.style.width = '';
        els.percentText.textContent = snapshot.status === 'processing' ? 'FFmpeg' : 'Working';
    } else {
        els.fill.classList.remove('is-indeterminate');
        els.fill.style.width = `${Math.min(100, Math.max(0, snapshot.percent))}%`;
        els.percentText.textContent = `${Math.round(snapshot.percent)}%`;
    }

    if (els.stats) {
        const parts = [];
        const dl = formatBytes(snapshot.downloaded_bytes);
        const total = formatBytes(snapshot.total_bytes);
        if (dl && total) parts.push(`${dl} / ${total}`);
        else if (dl) parts.push(dl);

        const speed = formatBytes(snapshot.speed);
        if (speed) parts.push(`${speed}/s`);

        const eta = formatEta(snapshot.eta);
        if (eta !== null && snapshot.status === 'downloading') parts.push(`ETA ${eta}`);

        if (parts.length > 0) {
            els.stats.textContent = parts.join(' · ');
            els.stats.hidden = false;
        } else {
            els.stats.hidden = true;
        }
    }
}

function finishProgressError(message) {
    stopProgressTracking();
    const els = getProgressEls();
    els.box.classList.add('is-error');
    els.fill.classList.remove('is-indeterminate');
    els.fill.style.width = '100%';
    els.fill.style.backgroundColor = 'var(--danger)';
    els.statusText.textContent = message || 'Download failed.';
    els.percentText.textContent = 'Error';
    if (els.stats) els.stats.hidden = true;
    isDownloading = false;
    setDownloadButtonsDisabled(false);
}

function finishProgressSuccess(result) {
    stopProgressTracking();
    const els = getProgressEls();
    els.box.classList.add('is-done');
    els.fill.classList.remove('is-indeterminate');
    els.fill.style.width = '100%';
    els.fill.style.backgroundColor = 'var(--success)';
    els.statusText.textContent = `Ready: ${result.download_name || 'file'}`;
    els.percentText.textContent = result.file_size_label || 'Done';
    if (els.stats) els.stats.hidden = true;

    const safeDlUrl = safeHttpUrl(result.download_url);
    if (safeDlUrl) {
        els.manualLink.href = safeDlUrl;
        els.manualLink.download = result.download_name || '';
        els.footer.hidden = false;

        const anchor = document.createElement('a');
        anchor.href = safeDlUrl;
        anchor.download = result.download_name || '';
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
    }

    isDownloading = false;
    setDownloadButtonsDisabled(false);

    progressHideTimer = setTimeout(() => {
        if (!isDownloading) {
            els.box.hidden = true;
        }
    }, 12000);
}

function pollJobStatus(statusUrl, retriesLeft = 5) {
    activePollTimer = setTimeout(async () => {
        try {
            const response = await fetch(statusUrl, { cache: 'no-store' });
            if (!response.ok) {
                if (response.status === 404) {
                    finishProgressError('Download job expired on the server.');
                    return;
                }
                throw new Error(`HTTP ${response.status}`);
            }

            const snapshot = await response.json();
            if (snapshot.status === 'completed' && snapshot.result) {
                finishProgressSuccess(snapshot.result);
                return;
            }
            if (snapshot.status === 'error') {
                finishProgressError(snapshot.error || 'Download failed.');
                return;
            }

            renderProgress(snapshot);
            pollJobStatus(statusUrl, 5);
        } catch {
            if (retriesLeft > 0) {
                pollJobStatus(statusUrl, retriesLeft - 1);
            } else {
                finishProgressError('Lost connection while checking download status.');
            }
        }
    }, 1200);
}

function trackJobProgress(streamUrl, statusUrl) {
    if (typeof EventSource === 'undefined' || !streamUrl) {
        pollJobStatus(statusUrl);
        return;
    }

    const es = new EventSource(streamUrl);
    activeEventSource = es;
    let settled = false;

    es.addEventListener('progress', (event) => {
        try {
            const snapshot = JSON.parse(event.data);
            renderProgress(snapshot);
        } catch {
            // Ignore malformed progress tick
        }
    });

    es.addEventListener('complete', (event) => {
        settled = true;
        try {
            const snapshot = JSON.parse(event.data);
            if (snapshot.result) {
                finishProgressSuccess(snapshot.result);
            } else {
                finishProgressError('Download finished without file info.');
            }
        } catch {
            pollJobStatus(statusUrl);
        }
    });

    es.addEventListener('failed', (event) => {
        settled = true;
        try {
            const snapshot = JSON.parse(event.data);
            finishProgressError(snapshot.error || 'Download failed.');
        } catch {
            finishProgressError('Download failed.');
        }
    });

    es.onerror = () => {
        if (settled) return;
        es.close();
        if (activeEventSource === es) activeEventSource = null;
        // Seamless fallback if Cloudflare/network closes the SSE stream mid-job
        pollJobStatus(statusUrl);
    };
}

async function triggerDownload(formatId, mediaType, bitrate) {
    if (!currentAnalysisData || isDownloading) return;

    stopProgressTracking();
    if (progressHideTimer) {
        clearTimeout(progressHideTimer);
        progressHideTimer = null;
    }

    const els = getProgressEls();
    const startTime = document.getElementById('trimStart').value.trim() || null;
    const endTime = document.getElementById('trimEnd').value.trim() || null;

    isDownloading = true;
    setDownloadButtonsDisabled(true);

    els.box.className = 'download-progress-box';
    els.box.hidden = false;
    els.footer.hidden = true;
    if (els.stats) els.stats.hidden = true;
    els.fill.style.backgroundColor = '';
    els.fill.style.width = '';
    els.fill.classList.add('is-indeterminate');
    els.statusText.textContent = 'Starting download job...';
    els.percentText.textContent = 'Queued';
    els.box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });

    try {
        const response = await fetch('/api/download/start', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                url: currentAnalysisData.webpage_url || currentAnalysisData.url,
                format_id: formatId,
                type: mediaType,
                bitrate: bitrate || null,
                start_time: startTime,
                end_time: endTime,
            }),
        });

        let data = {};
        try {
            data = await response.json();
        } catch {
            data = {};
        }

        if (!response.ok || data.error || !data.job_id) {
            finishProgressError(data.error || `Could not start download (HTTP ${response.status}).`);
            return;
        }

        trackJobProgress(data.stream_url, data.status_url);
    } catch {
        finishProgressError('Download failed due to a network error.');
    }
}
