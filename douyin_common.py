import re
from urllib.parse import urlsplit


USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
IMAGE_HOSTS = ('.douyinpic.com', '.byteimg.com')


def extract_urls(text):
    urls = re.findall(r'https?://[^\s<>"\'，。；：！？、）》」』]+', text, re.IGNORECASE)
    return [url.rstrip('.,;:!?)]}') for url in urls]


def image_host(url):
    return (urlsplit(url).hostname or '').lower().endswith(IMAGE_HOSTS)


def pick_image_url(image, *, allowed=None):
    allowed = image_host if allowed is None else allowed
    for key in ('watermark_free_download_url_list', 'url_list'):
        for url in image.get(key) or []:
            if isinstance(url, str) and url.startswith('https://') and allowed(url):
                return url
    return ''


def safe_text(value):
    return str(value or '').encode('utf-8', 'replace').decode('utf-8')


def meta_info(page):
    try:
        content = page.eval_on_selector('meta[name="description"]', 'el => el.content') or ''
    except Exception:
        content = ''
    match = re.search(r' - (.+?)于(\d{8})发布在抖音', content)
    author = safe_text(match.group(1).strip()) if match else ''
    date = ''
    if match:
        date = f'{match.group(2)[:4]}-{match.group(2)[4:6]}-{match.group(2)[6:]}'
    return author, date, content


def page_title(page):
    return safe_text(re.sub(r'\s*-\s*抖音\s*$', '', page.title()).strip())


def dom_author(page):
    try:
        text = page.eval_on_selector('[data-e2e="user-info"]', 'el => el.innerText') or ''
    except Exception:
        text = ''
    return safe_text(next((line.strip() for line in text.splitlines() if line.strip()), ''))


def dom_images(page, *, allowed=None):
    allowed = image_host if allowed is None else allowed
    urls = page.eval_on_selector_all(
        'img[src*="aweme-images"]',
        'els => els.map(e => e.currentSrc || e.src)')
    seen, result = set(), []
    for url in urls:
        if not allowed(url):
            continue
        match = re.search(r'/tos-cn-i-[^/]+/([^~?]+)', url)
        key = match.group(1) if match else url.split('?')[0]
        if key not in seen:
            seen.add(key)
            result.append(url)
    return result


def dom_video(page, *, allowed=None, attempts=10):
    for _ in range(attempts):
        videos = page.eval_on_selector_all(
            'video',
            'els => els.map(e => ({src: e.currentSrc || e.src, w: e.videoWidth, h: e.videoHeight}))')
        for video in videos:
            src = video.get('src') or ''
            if src.startswith('https://') and (allowed(src) if allowed is not None else 'douyinvod.com' in src):
                return src
        try:
            page.evaluate('document.querySelector("video") && document.querySelector("video").play().catch(() => {})')
        except Exception:
            pass
        page.wait_for_timeout(1000)
    return ''
