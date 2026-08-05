// OmniSave Frontend Application JavaScript

let currentAnalysisData = null;

document.addEventListener('DOMContentLoaded', () => {
    const mediaUrlInput = document.getElementById('mediaUrl');
    const clearBtn = document.getElementById('clearBtn');
    const pasteBtn = document.getElementById('pasteBtn');
    const pasteHeaderBtn = document.getElementById('pasteHeaderBtn');

    // Handle Input Clear Button toggle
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

    // Paste from Clipboard functionality
    const handlePaste = async () => {
        try {
            const text = await navigator.clipboard.readText();
            if (text) {
                mediaUrlInput.value = text;
                clearBtn.style.display = 'block';
                detectInputPlatform(text);
                analyzeUrl();
            }
        } catch (err) {
            console.error('Clipboard access denied or unavailable', err);
            mediaUrlInput.focus();
        }
    };

    if (pasteBtn) pasteBtn.addEventListener('click', handlePaste);
    if (pasteHeaderBtn) pasteHeaderBtn.addEventListener('click', handlePaste);
});

function detectInputPlatform(url) {
    const iconContainer = document.getElementById('platformDetectIcon');
    const urlLower = url.toLowerCase();

    if (urlLower.includes('youtube.com') || urlLower.includes('youtu.be')) {
        iconContainer.innerHTML = '<i class="fa-brands fa-youtube" style="color:#FF0000"></i>';
    } else if (urlLower.includes('instagram.com')) {
        iconContainer.innerHTML = '<i class="fa-brands fa-instagram" style="color:#E1306C"></i>';
    } else if (urlLower.includes('tiktok.com')) {
        iconContainer.innerHTML = '<i class="fa-brands fa-tiktok" style="color:#00F2FE"></i>';
    } else if (urlLower.includes('twitter.com') || urlLower.includes('x.com')) {
        iconContainer.innerHTML = '<i class="fa-brands fa-x-twitter" style="color:#1DA1F2"></i>';
    } else if (urlLower.includes('pinterest.com') || urlLower.includes('pin.it')) {
        iconContainer.innerHTML = '<i class="fa-brands fa-pinterest" style="color:#E60023"></i>';
    } else if (urlLower.includes('facebook.com') || urlLower.includes('fb.watch')) {
        iconContainer.innerHTML = '<i class="fa-brands fa-facebook" style="color:#1877F2"></i>';
    } else {
        resetPlatformIcon();
    }
}

function resetPlatformIcon() {
    document.getElementById('platformDetectIcon').innerHTML = '<i class="fa-solid fa-link"></i>';
}

async function analyzeUrl() {
    const url = document.getElementById('mediaUrl').value.trim();
    if (!url) return;

    const loaderBox = document.getElementById('loaderBox');
    const errorBox = document.getElementById('errorBox');
    const resultCard = document.getElementById('resultCard');
    const fetchBtn = document.getElementById('fetchBtn');

    // UI state reset
    loaderBox.style.display = 'block';
    errorBox.style.display = 'none';
    resultCard.style.display = 'none';
    fetchBtn.disabled = true;

    try {
        const response = await fetch('/api/analyze', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url: url })
        });

        const data = await response.json();
        loaderBox.style.display = 'none';
        fetchBtn.disabled = false;

        if (!response.ok || data.error) {
            document.getElementById('errorText').innerText = data.error || 'Failed to analyze media link.';
            errorBox.style.display = 'flex';
            return;
        }

        currentAnalysisData = data;
        renderResult(data);

    } catch (err) {
        loaderBox.style.display = 'none';
        fetchBtn.disabled = false;
        document.getElementById('errorText').innerText = 'Network error. Please try again.';
        errorBox.style.display = 'flex';
    }
}

function renderResult(data) {
    const resultCard = document.getElementById('resultCard');
    const resPlatformTag = document.getElementById('resPlatformTag');
    const resDuration = document.getElementById('resDuration');
    const resThumbnail = document.getElementById('resThumbnail');
    const resTitle = document.getElementById('resTitle');
    const resAuthor = document.getElementById('resAuthor');

    // Platform Tag
    const pf = data.platform || { name: 'Media', icon: 'globe', color: '#6366F1' };
    let iconClass = 'fa-solid fa-globe';
    if (pf.icon === 'youtube') iconClass = 'fa-brands fa-youtube';
    if (pf.icon === 'instagram') iconClass = 'fa-brands fa-instagram';
    if (pf.icon === 'tiktok') iconClass = 'fa-brands fa-tiktok';
    if (pf.icon === 'twitter') iconClass = 'fa-brands fa-x-twitter';
    if (pf.icon === 'pinterest') iconClass = 'fa-brands fa-pinterest';
    if (pf.icon === 'facebook') iconClass = 'fa-brands fa-facebook';

    resPlatformTag.innerHTML = `<i class="${iconClass}" style="color:${pf.color}"></i> ${pf.name}`;
    
    // Duration
    if (data.duration) {
        resDuration.innerHTML = `<i class="fa-regular fa-clock"></i> ${data.duration}`;
        resDuration.style.display = 'inline-block';
    } else {
        resDuration.style.display = 'none';
    }

    // Details
    resThumbnail.src = data.thumbnail || 'https://via.placeholder.com/320x180?text=No+Thumbnail';
    resTitle.innerText = data.title;
    resAuthor.innerHTML = `<i class="fa-solid fa-user"></i> ${data.uploader}`;

    // Render Video Formats
    const videoList = document.getElementById('videoFormatsList');
    videoList.innerHTML = '';

    (data.video_formats || []).forEach(fmt => {
        const item = document.createElement('div');
        item.className = 'format-item';
        item.innerHTML = `
            <div class="format-info">
                <span class="res-tag">${fmt.resolution}</span>
                <span class="size-tag">${fmt.size}</span>
            </div>
            <button class="btn btn-primary btn-dl-item" onclick="triggerDownload('${fmt.format_id}', 'video')">
                <i class="fa-solid fa-download"></i> Download
            </button>
        `;
        videoList.appendChild(item);
    });

    // Render Audio Formats
    const audioList = document.getElementById('audioFormatsList');
    audioList.innerHTML = '';

    (data.audio_formats || []).forEach(fmt => {
        const item = document.createElement('div');
        item.className = 'format-item';
        item.innerHTML = `
            <div class="format-info">
                <span class="res-tag">${fmt.resolution}</span>
                <span class="size-tag">MP3 320kbps</span>
            </div>
            <button class="btn btn-secondary btn-dl-item" onclick="triggerDownload('${fmt.format_id}', 'audio')">
                <i class="fa-solid fa-music"></i> Extract MP3
            </button>
        `;
        audioList.appendChild(item);
    });

    // Render Video Info Details
    const infoViews = document.getElementById('infoViews');
    const infoDate = document.getElementById('infoDate');
    const infoDescription = document.getElementById('infoDescription');

    infoViews.innerHTML = `<i class="fa-solid fa-eye"></i> ${data.views || 'Views N/A'}`;
    infoDate.innerHTML = `<i class="fa-regular fa-calendar"></i> Published: ${data.upload_date || 'Date N/A'}`;
    infoDescription.innerText = data.description || 'No description provided for this media.';

    resultCard.style.display = 'block';
    resultCard.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

function switchTab(tabName) {
    const tabs = document.querySelectorAll('.tab-btn');
    const contents = document.querySelectorAll('.tab-content');

    tabs.forEach(t => t.classList.remove('active'));
    contents.forEach(c => c.classList.remove('active'));

    if (tabName === 'video') {
        tabs[0].classList.add('active');
        document.getElementById('videoTab').classList.add('active');
    } else if (tabName === 'audio') {
        tabs[1].classList.add('active');
        document.getElementById('audioTab').classList.add('active');
    } else if (tabName === 'info') {
        tabs[2].classList.add('active');
        document.getElementById('infoTab').classList.add('active');
    } else if (tabName === 'images') {
        tabs[3].classList.add('active');
        document.getElementById('imagesTab').classList.add('active');
    }
}

function toggleTrimmer() {
    const body = document.getElementById('trimmerBody');
    const chevron = document.getElementById('trimmerChevron');
    if (body.style.display === 'none') {
        body.style.display = 'block';
        chevron.style.transform = 'rotate(180deg)';
    } else {
        body.style.display = 'none';
        chevron.style.transform = 'rotate(0deg)';
    }
}

async function triggerDownload(formatId, mediaType) {
    if (!currentAnalysisData) return;

    const progressBox = document.getElementById('progressBox');
    const statusText = document.getElementById('progressStatusText');
    const progressFill = document.getElementById('progressFill');
    const progressPercent = document.getElementById('progressPercent');

    const startTime = document.getElementById('trimStart') ? document.getElementById('trimStart').value.trim() : null;
    const endTime = document.getElementById('trimEnd') ? document.getElementById('trimEnd').value.trim() : null;

    progressBox.style.display = 'block';
    progressBox.scrollIntoView({ behavior: 'smooth' });

    let isSegment = (startTime && startTime !== '0:00' && startTime !== '0') || (endTime && endTime !== '');
    statusText.innerText = isSegment ? 'Cutting & downloading target clip segment...' : (mediaType === 'audio' ? 'Extracting MP3 audio track...' : 'Preparing high quality video file...');
    progressFill.style.width = '35%';
    progressPercent.innerText = '35%';

    try {
        const response = await fetch('/api/download', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                url: currentAnalysisData.webpage_url,
                format_id: formatId,
                type: mediaType,
                start_time: startTime,
                end_time: endTime
            })
        });

        const data = await response.json();

        if (!response.ok || data.error) {
            statusText.innerText = 'Download error: ' + (data.error || 'Server error');
            progressFill.style.background = '#EF4444';
            return;
        }

        progressFill.style.width = '100%';
        progressPercent.innerText = '100%';
        statusText.innerText = 'File clip ready! Triggering download...';

        const downloadAnchor = document.createElement('a');
        downloadAnchor.href = data.download_url;
        downloadAnchor.download = data.download_name;
        document.body.appendChild(downloadAnchor);
        downloadAnchor.click();
        downloadAnchor.remove();

        setTimeout(() => {
            progressBox.style.display = 'none';
            progressFill.style.width = '0%';
        }, 5000);

    } catch (err) {
        statusText.innerText = 'Download failed due to network issues.';
        progressFill.style.background = '#EF4444';
    }
}

