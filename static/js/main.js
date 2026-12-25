// OmniSave frontend - analyze, render results, download video/audio/clips.

let currentAnalysisData = null;

const PLACEHOLDER_THUMB =
    'data:image/svg+xml;utf8,' +
    encodeURIComponent(
        '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360">' +
        '<rect width="100%" height="100%" fill="#111827"/>' +
        '<text x="50%" y="52%" fill="#94A3B8" font-family="sans-serif" font-size="22" ' +
        'text-anchor="middle">No thumbnail</text></svg>'
    );

const PLATFORM_ICONS = {
    youtube: 'fa-brands fa-youtube',
    instagram: 'fa-brands fa-instagram',
    tiktok: 'fa-brands fa-tiktok',
    twitter: 'fa-brands fa-x-twitter',
    pinterest: 'fa-brands fa-pinterest',
    facebook: 'fa-brands fa-facebook',
    vimeo: 'fa-brands fa-vimeo-v',
    reddit: 'fa-brands fa-reddit-alien',
    soundcloud: 'fa-brands fa-soundcloud',
    twitch: 'fa-brands fa-twitch',
    globe: 'fa-solid fa-globe',
};

function getHostname(url) {
    const text = String(url || '').trim();
    if (!text) return '';
    const withScheme = /^https?:\/\//i.test(text) ? text : `https://${text}`;
    try {
        return new URL(withScheme).hostname.toLowerCase();
    } catch {
        return '';
    }
}

function isDomain(host, domain) {
    return host === domain || host.endsWith(`.${domain}`);
}

function normalizeUrl(raw) {
    const text = String(raw || '').trim();
    if (!text) return '';
    if (/^https?:\/\//i.test(text)) return text;
    if (!/\s/.test(text) && text.includes('.')) return `https://${text}`;
    return text;
}

function isValidHttpUrl(raw) {
    const text = normalizeUrl(raw);
    if (!text) return false;
    try {
        const parsed = new URL(text);
        return (parsed.protocol === 'http:' || parsed.protocol === 'https:') && !!parsed.hostname;
    } catch {
        return false;
    }
}

function detectInputPlatform(url) {
    const iconContainer = document.getElementById('platformDetectIcon');
    const host = getHostname(url);
    if (!host) {
        resetPlatformIcon();
        return;
    }
    const setIcon = (cls, color) => {
        iconContainer.innerHTML = `<i class="${cls}" style="color:${color}"></i>`;
    };
    if (isDomain(host, 'youtube.com') || isDomain(host, 'youtu.be')) setIcon('fa-brands fa-youtube', '#FF0000');
    else if (isDomain(host, 'instagram.com')) setIcon('fa-brands fa-instagram', '#E1306C');
    else if (isDomain(host, 'tiktok.com')) setIcon('fa-brands fa-tiktok', '#00F2FE');
    else if (isDomain(host, 'twitter.com') || isDomain(host, 'x.com') || isDomain(host, 't.co')) setIcon('fa-brands fa-x-twitter', '#1DA1F2');
    else if (isDomain(host, 'pinterest.com') || isDomain(host, 'pin.it')) setIcon('fa-brands fa-pinterest', '#E60023');
    else if (isDomain(host, 'facebook.com') || isDomain(host, 'fb.watch')) setIcon('fa-brands fa-facebook', '#1877F2');
    else if (isDomain(host, 'vimeo.com')) setIcon('fa-brands fa-vimeo-v', '#1AB7EA');
    else if (isDomain(host, 'reddit.com') || isDomain(host, 'redd.it')) setIcon('fa-brands fa-reddit-alien', '#FF4500');
    else if (isDomain(host, 'soundcloud.com')) setIcon('fa-brands fa-soundcloud', '#FF5500');
    else if (isDomain(host, 'twitch.tv')) setIcon('fa-brands fa-twitch', '#9146FF');
    else resetPlatformIcon();
}

function resetPlatformIcon() {
    document.getElementById('platformDetectIcon').innerHTML = '<i class="fa-solid fa-link"></i>';
}

function showError(message) {
    document.getElementById('errorText').textContent = message;
    document.getElementById('errorBox').style.display = 'flex';
}

function hideError() {
    document.getElementById('errorBox').style.display = 'none';
}

function setLoading(isLoading) {
    const fetchBtn = document.getElementById('fetchBtn');
    const loaderBox = document.getElementById('loaderBox');
    loaderBox.style.display = isLoading ? 'block' : 'none';
    fetchBtn.disabled = isLoading;
    fetchBtn.innerHTML = isLoading
        ? '<span class="btn-text">Analyzing...</span> <i class="fa-solid fa-circle-notch fa-spin"></i>'
        : '<span class="btn-text">Download</span> <i class="fa-solid fa-arrow-right"></i>';
}

async function analyzeUrl() {
    const input = document.getElementById('mediaUrl');
    const url = normalizeUrl(input.value);
    if (!url) return;
    if (!isValidHttpUrl(url)) {
        showError('Please paste a valid http(s) link, e.g. https://www.youtube.com/watch?v=...');
        return;
    }
    input.value = url;

    hideError();
    document.getElementById('resultCard').style.display = 'none';
    setLoading(true);

    try {
        const response = await fetch('/api/analyze', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url }),
        });
        let data;
        try {
            data = await response.json();
        } catch {
            showError('Server returned an unexpected response. Please try again.');
            return;
        }
        if (!response.ok || data.error) {
            showError(data.error || 'Failed to analyze media link.');
            return;
        }
        currentAnalysisData = data;
        renderResult(data);
    } catch {
        showError('Network error. Please try again.');
    } finally {
        setLoading(false);
    }
}

function buildFormatItem(fmt, isAudio) {
    const item = document.createElement('div');
    item.className = 'format-item';

    const info = document.createElement('div');
    info.className = 'format-info';

    if (isAudio) {
        const icon = document.createElement('i');
        icon.className = 'fa-solid fa-music audio-ico';
        info.appendChild(icon);
    }

    const resTag = document.createElement('span');
    resTag.className = 'res-tag';
    resTag.textContent = fmt.label || fmt.resolution || 'Audio';
    info.appendChild(resTag);

    if (fmt.size) {
        const sizeTag = document.createElement('span');
        sizeTag.className = 'size-tag';
        sizeTag.textContent = fmt.size;
        info.appendChild(sizeTag);
    }

    const button = document.createElement('button');
    button.type = 'button';
    button.className = `btn ${isAudio ? 'btn-secondary' : 'btn-primary'} btn-dl-item`;
    button.dataset.download = isAudio ? 'audio' : 'video';
    button.dataset.formatId = fmt.format_id || 'best';
    if (isAudio) button.dataset.audioFormat = fmt.audio_format || 'mp3';
    button.innerHTML = isAudio
        ? '<i class="fa-solid fa-music"></i> Extract'
        : '<i class="fa-solid fa-download"></i> Download';

    item.appendChild(info);
    item.appendChild(button);
    return item;
}

function buildImageCard(image) {
    const card = document.createElement('div');
    card.className = 'image-card';

    const img = document.createElement('img');
    img.src = image.thumbnail || image.url || PLACEHOLDER_THUMB;
    img.alt = image.title || 'Image';
    img.loading = 'lazy';

    const meta = document.createElement('div');
    meta.className = 'image-meta';

    const title = document.createElement('span');
    title.className = 'image-title';
    title.textContent = image.title || 'Image';
    meta.appendChild(title);

    if (image.url) {
        const link = document.createElement('a');
        link.className = 'image-dl';
        link.href = image.url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.innerHTML = '<i class="fa-solid fa-download"></i> Download';
        meta.appendChild(link);
    }

    card.appendChild(img);
    card.appendChild(meta);
    return card;
}

function switchTab(tabName) {
    const panels = {
        video: 'videoTab',
        audio: 'audioTab',
        info: 'infoTab',
        images: 'imagesTab',
    };
    document.querySelectorAll('[data-tab]').forEach((btn) => {
        btn.classList.toggle('active', btn.dataset.tab === tabName);
    });
    Object.entries(panels).forEach(([name, id]) => {
        document.getElementById(id).classList.toggle('active', name === tabName);
    });
}

function applyMediaKind(kind) {
    const showVideo = kind === 'video';
    const showAudio = kind === 'video' || kind === 'audio';
    const showImages = kind === 'image' || kind === 'gallery';
    document.getElementById('videoTabBtn').style.display = showVideo ? '' : 'none';
    document.getElementById('audioTabBtn').style.display = showAudio ? '' : 'none';
    document.getElementById('imagesTabBtn').style.display = showImages ? '' : 'none';
    if (kind === 'audio') switchTab('audio');
    else if (showImages) switchTab('images');
    else switchTab('video');
}

function renderResult(data) {
    const resultCard = document.getElementById('resultCard');
    const resPlatformTag = document.getElementById('resPlatformTag');
    const resDuration = document.getElementById('resDuration');
    const resThumbnail = document.getElementById('resThumbnail');
    const resTitle = document.getElementById('resTitle');
    const resAuthor = document.getElementById('resAuthor');

    const pf = data.platform || { name: 'Media', icon: 'globe', color: '#34D399' };
    resPlatformTag.textContent = '';
    const tagIcon = document.createElement('i');
    tagIcon.className = PLATFORM_ICONS[pf.icon] || PLATFORM_ICONS.globe;
    tagIcon.style.color = pf.color || '#34D399';
    resPlatformTag.appendChild(tagIcon);
    resPlatformTag.appendChild(document.createTextNode(` ${pf.name}`));

    if (data.duration) {
        resDuration.textContent = '';
        const clock = document.createElement('i');
        clock.className = 'fa-regular fa-clock';
        resDuration.appendChild(clock);
        resDuration.appendChild(document.createTextNode(` ${data.duration}`));
        resDuration.style.display = 'inline-block';
    } else {
        resDuration.style.display = 'none';
    }

    resThumbnail.src = data.thumbnail || PLACEHOLDER_THUMB;
    resTitle.textContent = data.title || 'Media Download';
    resAuthor.textContent = '';
    const userIcon = document.createElement('i');
    userIcon.className = 'fa-solid fa-user';
    resAuthor.appendChild(userIcon);
    resAuthor.appendChild(document.createTextNode(` ${data.uploader || 'Unknown Creator'}`));

    const videoList = document.getElementById('videoFormatsList');
    videoList.textContent = '';
    (data.video_formats || []).forEach((fmt) => videoList.appendChild(buildFormatItem(fmt, false)));

    const audioList = document.getElementById('audioFormatsList');
    audioList.textContent = '';
    (data.audio_formats || []).forEach((fmt) => audioList.appendChild(buildFormatItem(fmt, true)));

    const imagesList = document.getElementById('imagesList');
    imagesList.textContent = '';
    const images = data.images || [];
    images.forEach((image) => imagesList.appendChild(buildImageCard(image)));
    document.getElementById('imgCount').textContent = String(images.length);

    document.getElementById('infoViews').textContent = data.views || 'Views N/A';
    document.getElementById('infoDate').textContent = data.upload_date
        ? `Published: ${data.upload_date}`
        : 'Published: N/A';
    document.getElementById('infoDescription').textContent =
        data.description || 'No description provided for this media.';

    applyMediaKind(data.media_kind || 'video');
    resultCard.style.display = 'block';
    resultCard.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

function toggleTrimmer() {
    const body = document.getElementById('trimmerBody');
    const chevron = document.getElementById('trimmerChevron');
    const isOpen = body.style.display !== 'none';
    body.style.display = isOpen ? 'none' : 'block';
    chevron.style.transform = isOpen ? 'rotate(0deg)' : 'rotate(180deg)';
}

function resetProgress() {
    const fill = document.getElementById('progressFill');
    fill.style.width = '0%';
    fill.style.background = '';
    document.getElementById('progressPercent').textContent = '0%';
}

async function triggerDownload(formatId, mediaType, audioFormat, button) {
    if (!currentAnalysisData) return;

    const progressBox = document.getElementById('progressBox');
    const statusText = document.getElementById('progressStatusText');
    const progressFill = document.getElementById('progressFill');
    const progressPercent = document.getElementById('progressPercent');

    const startRaw = (document.getElementById('trimStart').value || '').trim();
    const endRaw = (document.getElementById('trimEnd').value || '').trim();
    const hasStart = startRaw !== '' && startRaw !== '0:00' && startRaw !== '0';
    const hasEnd = endRaw !== '';
    const isSegment = hasStart || hasEnd;

    const payload = {
        url: currentAnalysisData.webpage_url,
        format_id: formatId,
        type: mediaType,
    };
    if (mediaType === 'audio') payload.audio_format = audioFormat || 'mp3';
    if (hasStart || hasEnd) {
        payload.start_time = hasStart ? startRaw : '0:00';
        if (hasEnd) payload.end_time = endRaw;
    }

    resetProgress();
    progressBox.style.display = 'block';
    progressBox.scrollIntoView({ behavior: 'smooth' });
    if (isSegment) statusText.textContent = 'Cutting & downloading clip segment...';
    else if (mediaType === 'audio') statusText.textContent = `Extracting audio (${(audioFormat || 'mp3').toUpperCase()})...`;
    else statusText.textContent = 'Preparing high quality video file...';
    progressFill.style.width = '35%';
    progressPercent.textContent = '35%';
    if (button) button.disabled = true;

    try {
        const response = await fetch('/api/download', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        let data;
        try {
            data = await response.json();
        } catch {
            statusText.textContent = 'Server returned an unexpected response.';
            progressFill.style.background = '#EF4444';
            return;
        }
        if (!response.ok || data.error) {
            statusText.textContent = `Download error: ${data.error || 'Server error'}`;
            progressFill.style.background = '#EF4444';
            return;
        }

        progressFill.style.width = '100%';
        progressPercent.textContent = '100%';
        statusText.textContent = 'File ready! Starting download...';

        const anchor = document.createElement('a');
        anchor.href = data.download_url;
        anchor.download = data.download_name;
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();

        setTimeout(() => {
            progressBox.style.display = 'none';
            resetProgress();
        }, 5000);
    } catch {
        statusText.textContent = 'Download failed due to network issues.';
        progressFill.style.background = '#EF4444';
    } finally {
        if (button) button.disabled = false;
    }
}

document.addEventListener('DOMContentLoaded', () => {
    const mediaUrlInput = document.getElementById('mediaUrl');
    const clearBtn = document.getElementById('clearBtn');
    const pasteBtn = document.getElementById('pasteBtn');
    const pasteHeaderBtn = document.getElementById('pasteHeaderBtn');

    mediaUrlInput.addEventListener('input', () => {
        if (mediaUrlInput.value.trim() !== '') {
            clearBtn.style.display = 'block';
            detectInputPlatform(mediaUrlInput.value.trim());
        } else {
            clearBtn.style.display = 'none';
            resetPlatformIcon();
        }
    });

    clearBtn.addEventListener('click', () => {
        mediaUrlInput.value = '';
        clearBtn.style.display = 'none';
        resetPlatformIcon();
        mediaUrlInput.focus();
    });

    const handlePaste = async () => {
        try {
            const text = (await navigator.clipboard.readText() || '').trim();
            if (!text) {
                mediaUrlInput.focus();
                return;
            }
            mediaUrlInput.value = text;
            clearBtn.style.display = 'block';
            detectInputPlatform(text);
            if (isValidHttpUrl(text)) analyzeUrl();
            else mediaUrlInput.focus();
        } catch {
            mediaUrlInput.focus();
        }
    };

    if (pasteBtn) pasteBtn.addEventListener('click', handlePaste);
    if (pasteHeaderBtn) pasteHeaderBtn.addEventListener('click', handlePaste);

    document.getElementById('downloadForm').addEventListener('submit', (event) => {
        event.preventDefault();
        analyzeUrl();
    });

    document.getElementById('trimmerHeader').addEventListener('click', toggleTrimmer);

    document.querySelectorAll('[data-tab]').forEach((btn) => {
        btn.addEventListener('click', () => switchTab(btn.dataset.tab));
    });

    document.getElementById('videoFormatsList').addEventListener('click', (event) => {
        const btn = event.target.closest('[data-download]');
        if (btn) triggerDownload(btn.dataset.formatId, 'video', null, btn);
    });

    document.getElementById('audioFormatsList').addEventListener('click', (event) => {
        const btn = event.target.closest('[data-download]');
        if (btn) triggerDownload(btn.dataset.formatId, 'audio', btn.dataset.audioFormat, btn);
    });

    document.querySelectorAll('.badge[data-example]').forEach((badge) => {
        badge.addEventListener('click', () => {
            mediaUrlInput.value = badge.dataset.example;
            clearBtn.style.display = 'block';
            detectInputPlatform(badge.dataset.example);
            analyzeUrl();
        });
    });
});
