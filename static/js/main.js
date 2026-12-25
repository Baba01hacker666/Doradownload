// OmniSave Frontend JavaScript

let currentAnalysisData = null;
let isDownloading = false;
let progressHideTimer = null;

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

    // Platform badge
    const pf = data.platform || { name: 'Web Media', icon: 'globe', color: '#98A2B3' };
    const pfIcon = document.createElement('i');
    pfIcon.className = PLATFORM_ICON_MAP[pf.icon] || PLATFORM_ICON_MAP.globe;
    pfIcon.style.color = pf.color || '#98A2B3';
    resPlatformTag.replaceChildren(pfIcon, document.createTextNode(` ${pf.name}`));

    // FFmpeg status warning badge
    ffmpegBadge.hidden = data.ffmpeg_available !== false;

    // Duration
    if (data.duration) {
        const clockIcon = document.createElement('i');
        clockIcon.className = 'fa-regular fa-clock';
        resDuration.replaceChildren(clockIcon, document.createTextNode(` ${data.duration}`));
        resDuration.hidden = false;
    } else {
        resDuration.hidden = true;
    }

    // Thumbnail (hide box if missing or invalid)
    const thumbUrl = safeHttpUrl(data.thumbnail);
    if (thumbUrl) {
        resThumbnail.src = thumbUrl;
        previewBox.hidden = false;
    } else {
        resThumbnail.removeAttribute('src');
        previewBox.hidden = true;
    }

    // Title & creator
    resTitle.textContent = data.title || 'Media Download';
    const userIcon = document.createElement('i');
    userIcon.className = 'fa-solid fa-user';
    const authorSpan = document.createElement('span');
    authorSpan.textContent = data.uploader || 'Unknown Creator';
    resAuthor.replaceChildren(userIcon, authorSpan);

    // Clear previous trim inputs on new URL
    document.getElementById('trimStart').value = '';
    document.getElementById('trimEnd').value = '';

    // Video formats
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

        if (fmt.ext) {
            info.appendChild(createMetaTag(fmt.ext));
        }
        if (fmt.size) {
            info.appendChild(createMetaTag(fmt.size));
        }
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

    // Audio formats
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

        if (fmt.ext) {
            info.appendChild(createMetaTag(fmt.ext));
        }
        if (fmt.bitrate) {
            info.appendChild(createMetaTag(`${fmt.bitrate} kbps`));
        } else if (fmt.ext === 'm4a') {
            info.appendChild(createMetaTag('original'));
        }
        if (unavailable) {
            info.appendChild(createMetaTag('needs ffmpeg', 'is-warn'));
        }

        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'btn btn-secondary btn-dl-item';
        btn.dataset.unavailable = String(unavailable);
        btn.disabled = unavailable;

        const icon = document.createElement('i');
        icon.className = 'fa-solid fa-music';
        const label = unavailable
            ? 'Unavailable'
            : fmt.ext === 'mp3'
                ? 'Save MP3'
                : 'Save M4A';
        btn.append(icon, document.createTextNode(` ${label}`));
        btn.addEventListener('click', () => triggerDownload(fmt.format_id, 'audio', fmt.bitrate || null));

        row.append(info, btn);
        audioList.appendChild(row);
    });

    // Details tab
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

    // Gallery images tab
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

    // Always start on the Video tab for each fresh link
    switchTab('video');
    resultCard.hidden = false;
    resultCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

async function triggerDownload(formatId, mediaType, bitrate) {
    if (!currentAnalysisData || isDownloading) return;

    const progressBox = document.getElementById('progressBox');
    const statusText = document.getElementById('progressStatusText');
    const progressPercent = document.getElementById('progressPercent');
    const progressFill = document.getElementById('progressFill');
    const progressFooter = document.getElementById('progressFooter');
    const manualDownloadLink = document.getElementById('manualDownloadLink');

    const startTime = document.getElementById('trimStart').value.trim() || null;
    const endTime = document.getElementById('trimEnd').value.trim() || null;
    const isSegment = Boolean(startTime || endTime);

    if (progressHideTimer) {
        clearTimeout(progressHideTimer);
        progressHideTimer = null;
    }

    isDownloading = true;
    setDownloadButtonsDisabled(true);

    progressBox.className = 'download-progress-box';
    progressBox.hidden = false;
    progressFooter.hidden = true;
    progressFill.style.backgroundColor = '';
    progressFill.style.width = '';
    progressFill.classList.add('is-indeterminate');

    if (isSegment) {
        statusText.textContent = 'Cutting and processing clip segment...';
    } else if (mediaType === 'audio') {
        statusText.textContent = bitrate ? `Extracting MP3 (${bitrate} kbps)...` : 'Extracting M4A audio...';
    } else {
        statusText.textContent = 'Downloading and preparing video...';
    }
    progressPercent.textContent = 'Processing';
    progressBox.scrollIntoView({ behavior: 'smooth', block: 'nearest' });

    try {
        const response = await fetch('/api/download', {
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

        progressFill.classList.remove('is-indeterminate');

        if (!response.ok || data.error) {
            progressBox.classList.add('is-error');
            progressFill.style.width = '100%';
            progressFill.style.backgroundColor = 'var(--danger)';
            statusText.textContent = data.error || `Download failed (HTTP ${response.status}).`;
            progressPercent.textContent = 'Error';
            return;
        }

        progressBox.classList.add('is-done');
        progressFill.style.width = '100%';
        progressFill.style.backgroundColor = 'var(--success)';
        statusText.textContent = `Ready: ${data.download_name || 'file'}`;
        progressPercent.textContent = data.file_size_label || 'Done';

        const safeDlUrl = safeHttpUrl(data.download_url);
        if (safeDlUrl) {
            manualDownloadLink.href = safeDlUrl;
            manualDownloadLink.download = data.download_name || '';
            progressFooter.hidden = false;

            const anchor = document.createElement('a');
            anchor.href = safeDlUrl;
            anchor.download = data.download_name || '';
            document.body.appendChild(anchor);
            anchor.click();
            anchor.remove();
        }

        progressHideTimer = setTimeout(() => {
            if (!isDownloading) {
                progressBox.hidden = true;
            }
        }, 12000);
    } catch {
        progressFill.classList.remove('is-indeterminate');
        progressBox.classList.add('is-error');
        progressFill.style.width = '100%';
        progressFill.style.backgroundColor = 'var(--danger)';
        statusText.textContent = 'Download failed due to a network error.';
        progressPercent.textContent = 'Error';
    } finally {
        isDownloading = false;
        setDownloadButtonsDisabled(false);
    }
}
