import io
import json
import re
import shutil
from html.parser import HTMLParser
from http.client import HTTPException
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from PIL import Image, ImageOps

from douyin_common import USER_AGENT, dom_author, dom_images, dom_video, extract_urls, meta_info, page_title, pick_image_url
import video_sources


PAGE_HOSTS = {'douyin.com', 'www.douyin.com', 'm.douyin.com', 'iesdouyin.com', 'www.iesdouyin.com'}
SHORT_HOST = 'v.douyin.com'
PLAY_HOSTS = {*PAGE_HOSTS, 'api.amemv.com', 'aweme.snssdk.com'}
PHOTO_HOSTS = ('douyinpic.com', 'byteimg.com')
VIDEO_HOSTS = ('douyinvod.com',)
PHOTO_SUFFIXES = {'JPEG': '.jpg', 'PNG': '.png', 'WEBP': '.webp', 'GIF': '.gif', 'AVIF': '.avif'}
PAGE_LIMIT = 8 * 1024 * 1024
PHOTO_LIMIT = 30 * 1024 * 1024
VIDEO_LIMIT = 256 * 1024 * 1024
PIXEL_LIMIT = 40_000_000
POST_PATH = re.compile(r'/(?:share/)?(video|note|slides)/([0-9]{8,25})/?')
SHORT_PATH = re.compile(r'/[A-Za-z0-9_-]{3,64}/?')
SHARE_USER_AGENT = ('Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) '
                    'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1')
SCRIPT_IDS = {'RENDER_DATA', '__NEXT_DATA__', 'SIGI_STATE', '_ROUTER_DATA', '__INITIAL_STATE__', 'SSR_HYDRATED_DATA'}
SCRIPT_ASSIGNMENT = re.compile(r'\b(?:_ROUTER_DATA|__INITIAL_STATE__|SSR_HYDRATED_DATA)\s*=\s*')
MEDIA_ERROR = '抖音媒体暂时无法读取，链接可能已过期。请重新解析后再试。'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def https_parts(url):
    if not isinstance(url, str) or len(url) > 8192 or '\\' in url or re.search(r'[\x00-\x20\x7f]', url):
        return None
    try:
        parts = urlsplit(url)
        if parts.scheme == 'https' and parts.hostname and parts.netloc.lower() == parts.hostname and not parts.fragment:
            return parts
    except ValueError:
        pass
    return None


def page_parts(url):
    parts = https_parts(url)
    if parts and (douyin_post(parts) or (parts.hostname == SHORT_HOST and SHORT_PATH.fullmatch(parts.path))):
        return parts
    return None


def douyin_post(parts):
    if not parts or parts.hostname not in PAGE_HOSTS:
        return None
    match = POST_PATH.fullmatch(parts.path)
    if match:
        return 'note' if match[1] == 'slides' else match[1], match[2]
    if parts.hostname in ('douyin.com', 'www.douyin.com') and (parts.path in ('', '/') or parts.path.startswith('/user/')):
        identifiers = parse_qs(parts.query).get('modal_id', [])
        if len(identifiers) == 1 and re.fullmatch(r'[0-9]{8,25}', identifiers[0]):
            return 'video', identifiers[0]
    return None


def douyin_pages(post):
    kind, post_id = post
    share_kinds = ('note', 'slides', 'video') if kind == 'note' else ('video', 'note', 'slides')
    return [*(f'https://www.iesdouyin.com/share/{share_kind}/{post_id}/' for share_kind in share_kinds),
            f'https://www.douyin.com/{kind}/{post_id}']


def work_url(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 5000:
        raise ValueError('请输入一条抖音作品链接或分享文案。')
    urls = set()
    for url in extract_urls(text):
        url = url.split('#', 1)[0]
        parts = page_parts(url)
        if not parts:
            external = video_sources.work_url(https_parts(url))
            if external:
                urls.add(external)
            continue
        post = douyin_post(parts)
        if post:
            urls.add(f'https://www.douyin.com/{post[0]}/{post[1]}')
        else:
            urls.add(urlunsplit(('https', SHORT_HOST, parts.path.rstrip('/') + '/', '', '')))
    if len(urls) != 1:
        raise ValueError('请粘贴一条作品本身的分享链接或分享文案，例如从抖音 App 点「复制链接」。')
    return urls.pop()


def asset_url(url, kind):
    parts = https_parts(url)
    if not parts or kind not in ('photo', 'video'):
        return False
    hosts = PHOTO_HOSTS if kind == 'photo' else VIDEO_HOSTS
    return any(parts.hostname == host or parts.hostname.endswith('.' + host) for host in hosts) or (
        kind == 'video' and parts.hostname in PLAY_HOSTS and parts.path.rstrip('/') in ('/aweme/v1/play', '/aweme/v1/playwm'))


def external_cover(url, platform):
    parts = https_parts(url)
    return bool(parts and any(parts.hostname == host or parts.hostname.endswith('.' + host)
                              for name, _, hosts in video_sources.SITES.values() if name == platform for host in hosts))


def open_public(url, allowed, accept, deadline, referer=None, *, user_agent='Mozilla/5.0'):
    opener = build_opener(NoRedirect())
    headers = {'Accept': accept, 'Accept-Encoding': 'identity', 'User-Agent': user_agent}
    if referer:
        headers['Referer'] = referer
    for _ in range(6):
        if not allowed(url):
            raise ValueError('抖音链接跳转到了不支持的地址。')
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        try:
            return opener.open(Request(url, headers=headers), timeout=min(remaining, 12))
        except HTTPError as error:
            with error:
                location = error.headers.get('Location')
                if error.code not in (301, 302, 303, 307, 308) or not location:
                    raise
                url = urljoin(url, location)
    raise ValueError('抖音链接跳转次数过多。')


def copy_response(response, output, limit, deadline):
    size = response.headers.get('Content-Length')
    expected = int(size) if size and re.fullmatch(r'[0-9]{1,12}', size) else None
    if expected is not None and expected > limit:
        raise ValueError('这个文件超过了下载大小限制。')
    total = 0
    while block := response.read1(128 * 1024):
        total += len(block)
        if total > limit:
            raise ValueError('这个文件超过了下载大小限制。')
        if monotonic() > deadline:
            raise TimeoutError
        output.write(block)
    if response.status != 200 or not total or (expected is not None and total != expected):
        raise ValueError('返回的媒体文件不完整。')


def find_work(document, post_id):
    pending = [document]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            identifier = item.get('aweme_id') or item.get('awemeId') or item.get('id')
            if str(identifier) == post_id and (item.get('images') or item.get('video')):
                yield item
            pending.extend(reversed(list(item.values())))
        elif isinstance(item, list):
            pending.extend(reversed(item))


def select_url(value, kind):
    if isinstance(value, str):
        return value if asset_url(value, kind) else ''
    if isinstance(value, dict):
        if kind == 'photo':
            choices = {key: value[key] for key in ('watermark_free_download_url_list', 'url_list')
                       if isinstance(value.get(key), list)}
            original = pick_image_url(choices, allowed=lambda url: asset_url(url, 'photo'))
            if original:
                return original
        value = value.get('url_list') or value.get('urlList')
    if isinstance(value, list):
        return next((url for url in value if asset_url(url, kind)), '')
    return ''


def work_items(work):
    images = work.get('images')
    if isinstance(images, list) and images:
        return [{'id': f'photo-{number:02d}', 'kind': 'photo', 'label': f'照片 {number}', 'url': url}
                for number, image in enumerate(images[:100], 1) if (url := select_url(image, 'photo'))]

    video = work.get('video')
    if not isinstance(video, dict):
        return []
    playback = next((url for key in ('play_addr', 'playAddr', 'play_addr_h264', 'download_addr')
                     if (url := select_url(video.get(key), 'video'))), '')
    if not playback and isinstance(video.get('bit_rate'), list):
        playback = next((url for rate in video['bit_rate'] if isinstance(rate, dict)
                         if (url := select_url(rate.get('play_addr'), 'video'))), '')
    cover = select_url(video.get('origin_cover') or video.get('originCover'), 'photo') or select_url(video.get('cover'), 'photo')
    return video_items(playback, cover)


def video_items(playback, cover):
    items = []
    if playback:
        items.append({'id': 'video', 'kind': 'video', 'label': '视频', 'url': playback})
    if cover:
        items.append({'id': 'cover', 'kind': 'photo', 'label': '视频封面', 'url': cover})
    return items


class WorkPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta = {}
        self.title = ''
        self.title_open = False
        self.script = None
        self.documents = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'script':
            self.script = (attrs.get('id'), attrs.get('type'), [])
        elif tag == 'title':
            self.title_open = True
        elif tag == 'meta':
            key = attrs.get('property') or attrs.get('name')
            self.meta[key] = attrs.get('content') or ''

    def handle_data(self, data):
        if self.script is not None:
            self.script[2].append(data)
        elif self.title_open:
            self.title += data

    def handle_endtag(self, tag):
        if tag == 'title':
            self.title_open = False
        if tag != 'script' or self.script is None:
            return
        script_id, script_type, parts = self.script
        self.script = None
        content = ''.join(parts).strip()
        if script_id in SCRIPT_IDS or script_type == 'application/json':
            self.add_document(unquote(content) if content.startswith('%') else content)
        for assignment in SCRIPT_ASSIGNMENT.finditer(content):
            self.add_document(content, assignment.end())

    def add_document(self, content, start=0):
        try:
            document, _ = json.JSONDecoder().raw_decode(content, start)
        except (ValueError, RecursionError):
            return
        self.documents.append(document)


class ShareRedirect(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.source = source
        self.posts = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        target = attrs.get('href') if tag == 'a' else None
        if tag == 'meta' and (attrs.get('http-equiv') or '').casefold() == 'refresh':
            match = re.fullmatch(r'\s*\d+(?:\.\d+)?\s*;\s*url\s*=\s*(.+)', attrs.get('content') or '', re.IGNORECASE)
            if match:
                target = match[1].strip(' \t\"\'')
        if target:
            try:
                parts = page_parts(urljoin(self.source, target))
            except ValueError:
                return
            if post := douyin_post(parts):
                self.posts.add(post)


def label(value, length):
    return ' '.join(value.split())[:length] if isinstance(value, str) else ''


def parse_work_page(html, post, documents=()):
    kind, post_id = post
    page = WorkPage()
    page.feed(html)
    title = re.sub(r'\s*[-–|]\s*抖音\s*$', '', page.meta.get('og:title') or page.title)
    description = page.meta.get('description') or page.meta.get('og:description') or ''
    author_match = re.search(r' - (.{1,120}?)于[0-9]{8}发布在抖音', description)
    author = author_match[1] if author_match else page.meta.get('author')
    candidates = []
    for document in (*page.documents, *documents):
        for work in find_work(document, post_id):
            items = work_items(work)
            if any(item['id'] != 'cover' for item in items):
                nickname = work['author'].get('nickname') if isinstance(work.get('author'), dict) else None
                candidates.append((items, work.get('desc') or title, nickname or author))

    if kind == 'video':
        playback = next((url for key in ('og:video:secure_url', 'og:video:url', 'og:video')
                         if (url := select_url(page.meta.get(key), 'video'))), '')
        if playback:
            candidates.append((video_items(playback, select_url(page.meta.get('og:image'), 'photo')), title, author))

    if not candidates:
        return None
    items, title, author = max(candidates, key=lambda entry: (sum(item['id'] != 'cover' for item in entry[0]), len(entry[0])))
    if items[0]['id'].startswith('photo-'):
        kind = 'note'
    return {'post_id': post_id, 'source': f'https://www.douyin.com/{kind}/{post_id}',
            'title': label(title, 260) or '未命名作品', 'author': label(author, 100) or '未知作者', 'items': items}


def browser_work(page, post, documents=()):
    actual = douyin_post(page_parts(page.url))
    if not actual or actual[1] != post[1]:
        return None
    kind, post_id = actual
    result = parse_work_page(page.content(), (kind, post_id), documents)
    if result:
        return result
    images = dom_images(page, allowed=lambda url: asset_url(url, 'photo')) if kind == 'note' else []
    if images:
        items = [{'id': f'photo-{index:02d}', 'kind': 'photo', 'label': f'照片 {index}', 'url': url}
                 for index, url in enumerate(images[:100], 1)]
    else:
        playback = dom_video(page, allowed=lambda url: asset_url(url, 'video'), attempts=4)
        if not playback:
            return None
        covers = page.eval_on_selector_all('video[poster]',
            'els => els.map(e => ({source: e.currentSrc || e.src, poster: e.poster}))')
        cover = next((entry['poster'] for entry in covers
                      if entry['source'] == playback and asset_url(entry['poster'], 'photo')), '')
        items = video_items(playback, cover)
    author, _, _ = meta_info(page)
    return {'post_id': post_id, 'source': f'https://www.douyin.com/{kind}/{post_id}',
            'title': label(page_title(page), 260) or '未命名作品',
            'author': label(author or dom_author(page), 100) or '未知作者', 'items': items}


def resolve_browser(post):
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as error:
        raise ValueError('本机缺少 Playwright。请在启动工作台的 Python 环境中运行 python -m pip install playwright。') from error

    path = f'/{post[0]}/{post[1]}'
    documents = []

    def route_public_resource(route):
        request = route.request
        parts = https_parts(request.url)
        if request.resource_type == 'document':
            allowed = parts is not None and parts.hostname == 'www.douyin.com' and parts.path == path
        else:
            allowed = (request.resource_type in ('script', 'xhr', 'fetch') and parts is not None
                       and (parts.hostname in PAGE_HOSTS or parts.hostname.endswith(('.douyin.com', '.douyinstatic.com', '.bytescm.com'))))
        if not allowed:
            route.abort()
            return
        try:
            response = route.fetch(max_redirects=0, timeout=8000)
        except Error:
            route.abort()
            return
        try:
            if response.status in (301, 302, 303, 307, 308):
                route.abort()
            else:
                if (len(documents) < 3 and response.status == 200 and parts.hostname in PAGE_HOSTS
                        and parts.path.rstrip('/') == '/aweme/v1/web/aweme/detail'):
                    try:
                        body = response.body()
                        if len(body) <= PAGE_LIMIT:
                            document = json.loads(body)
                            if next(find_work(document, post[1]), None):
                                documents.append(document)
                    except (ValueError, RecursionError, Error):
                        pass
                route.fulfill(response=response)
        finally:
            response.dispose()

    try:
        with sync_playwright() as playwright:
            for channel in ('chrome', 'msedge'):
                try:
                    browser = playwright.chromium.launch(channel=channel)
                    break
                except Error:
                    continue
            else:
                executable = shutil.which('chromium') or shutil.which('chromium-browser')
                try:
                    browser = playwright.chromium.launch(executable_path=executable)
                except Error as error:
                    raise ValueError('未能启动本机 Chrome、Edge 或 Chromium，无法继续读取作品页面。') from error
            try:
                page = browser.new_page(user_agent=USER_AGENT, locale='zh-CN', service_workers='block')
                page.route('**/*', route_public_resource)
                page.goto('https://www.douyin.com' + path, wait_until='domcontentloaded', timeout=12000)
                until = monotonic() + 4
                while not documents and monotonic() < until:
                    page.wait_for_timeout(200)
                return browser_work(page, post, documents)
            finally:
                browser.close()
    except Error as error:
        raise ValueError('本机浏览器未能读取抖音作品页面。') from error


def resolve(text):
    url = work_url(text)
    if not page_parts(url):
        host = urlsplit(url).hostname
        if destination := video_sources.SHORT_HOSTS.get(host):
            def allowed(candidate):
                normalized = video_sources.work_url(https_parts(candidate))
                return bool(normalized and urlsplit(normalized).hostname in (host, destination))

            try:
                with open_public(url, allowed, 'text/html', monotonic() + 15) as response:
                    url = video_sources.work_url(https_parts(response.geturl()))
            except (OSError, ValueError, HTTPException) as error:
                raise ValueError('无法打开短链接，请试试作品页面的完整地址。') from error
            if urlsplit(url).hostname != destination:
                raise ValueError('短链接没有指向公开作品，请试试作品页面的完整地址。')
        return video_sources.resolve(url, external_cover)

    direct = douyin_post(page_parts(url))
    candidates = douyin_pages(direct) if direct else [url]
    seen = set()
    deadline = monotonic() + 35
    reached = False
    short_page_read = False
    proxy_denied = False
    rejected_status = None
    known_post = direct
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        output = io.BytesIO()
        try:
            with open_public(candidate, page_parts, 'text/html', deadline, user_agent=SHARE_USER_AGENT) as response:
                final = response.geturl()
                parts = page_parts(final)
                post = douyin_post(parts)
                if not parts or (known_post and post and post[1] != known_post[1]):
                    continue
                seen.add(final)
                copy_response(response, output, PAGE_LIMIT, deadline)
        except (OSError, ValueError, HTTPException) as error:
            if 'Tunnel connection failed: 403' in str(error):
                proxy_denied = True
            elif isinstance(error, HTTPError) and error.code in (401, 403, 429):
                rejected_status = error.code
            continue
        html = output.getvalue().decode('utf-8', 'replace')
        if not post:
            short_page_read = True
            redirect = ShareRedirect(final)
            redirect.feed(html)
            if not known_post and len(redirect.posts) == 1:
                known_post = redirect.posts.pop()
                candidates.extend(douyin_pages(known_post))
            continue
        if not known_post:
            known_post = post
            candidates.extend(douyin_pages(post))
        reached = True
        if result := parse_work_page(html, post):
            return {**result, 'platform': '抖音'}
    browser_failure = ''
    if known_post:
        try:
            if result := resolve_browser(known_post):
                return {**result, 'platform': '抖音'}
        except ValueError as error:
            browser_failure = f' {error}'
    if reached:
        raise ValueError('已打开抖音作品页面，但没有获取到可下载的视频或照片。' + browser_failure)
    if proxy_denied:
        raise ValueError('已识别抖音链接，但当前网络代理拒绝访问抖音（HTTP 403）。')
    if rejected_status:
        raise ValueError(f'已识别抖音链接，但抖音页面请求被拒绝（HTTP {rejected_status}）。' + browser_failure)
    if short_page_read and not known_post:
        raise ValueError('已打开抖音短链，但未能取得作品地址。请在浏览器打开短链，再复制跳转后的作品链接。')
    raise ValueError('已识别抖音链接，但无法打开作品页面。请检查电脑能否访问抖音。' + browser_failure)


def transfer_asset(item, stream):
    kind = item['kind']
    is_video = kind == 'video'
    deadline = monotonic() + (180 if is_video else 30)
    platform = item.get('platform')
    referer = next((f'https://{host}/' for host, (name, _, _) in video_sources.SITES.items() if name == platform),
                   'https://www.douyin.com/')

    def allowed(url):
        return external_cover(url, platform) if platform else asset_url(url, kind)

    try:
        with open_public(item['url'], allowed, '*/*', deadline, referer=referer) as response:
            copy_response(response, stream, VIDEO_LIMIT if is_video else PHOTO_LIMIT, deadline)
    except (URLError, TimeoutError, ConnectionError, HTTPException) as error:
        raise ValueError(MEDIA_ERROR) from error
    stream.seek(0)


def inspect_image(stream, preview=False):
    try:
        with Image.open(stream) as image:
            suffix = PHOTO_SUFFIXES.get(image.format)
            if not suffix or image.width * image.height > PIXEL_LIMIT:
                raise ValueError('照片格式不受支持，或分辨率过大。')
            image.load()
            if preview:
                oriented = ImageOps.exif_transpose(image)
                oriented.thumbnail((480, 480))
                output = io.BytesIO()
                oriented.convert('RGB').save(output, format='JPEG', quality=85)
                return output.getvalue()
            return suffix
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('收到的文件不是可读取的照片。') from error


def inspect_video(stream):
    length = stream.seek(0, io.SEEK_END)
    offset = 0
    found = set()
    for _ in range(4096):
        if offset + 8 > length:
            break
        stream.seek(offset)
        header = stream.read(8)
        size = int.from_bytes(header[:4], 'big')
        kind = header[4:]
        header_size = 8
        if size == 1:
            size = int.from_bytes(stream.read(8), 'big')
            header_size = 16
        elif size == 0:
            size = length - offset
        if size < header_size or offset + size > length:
            break
        if kind == b'ftyp' and size >= header_size + 8:
            found.add(kind)
        elif kind in (b'moov', b'mdat') and size > header_size:
            found.add(kind)
        offset += size
        if offset == length and found == {b'ftyp', b'moov', b'mdat'}:
            return '.mp4'
    raise ValueError('视频格式不受支持，或文件不完整。')


def fetch_asset(item, destination):
    if item.get('video_source'):
        video_sources.download(item['url'], destination, VIDEO_LIMIT)
        with destination.open('rb') as stream:
            return inspect_video(stream)
    with destination.open('w+b') as stream:
        transfer_asset(item, stream)
        return inspect_video(stream) if item['kind'] == 'video' else inspect_image(stream)


def preview_asset(item):
    if item['kind'] != 'photo':
        raise ValueError('这个素材没有照片预览。')
    with io.BytesIO() as stream:
        transfer_asset(item, stream)
        return inspect_image(stream, preview=True)
