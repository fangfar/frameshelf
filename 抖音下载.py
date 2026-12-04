import argparse
import io
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import requests
from PIL import Image

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print('缺少 Playwright，请先运行：pip install playwright')
    raise SystemExit(1)

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except AttributeError:
    pass

ROOT = Path(__file__).resolve().parent
DATA = ROOT / '工作台数据'
DEFAULT_OUT = ROOT / '待审查原图' / '抖音'
DEFAULT_PROFILE = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'DouyinDownload' / 'chrome-profile'
USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
HEADERS = {'User-Agent': USER_AGENT, 'Referer': 'https://www.douyin.com/'}
POST_API = '/aweme/v1/web/aweme/post/'
IMAGE_SUFFIX = ('.webp', '.jpg', '.jpeg', '.png')
IMAGE_HOSTS = ('.douyinpic.com', '.byteimg.com')


def log(message):
    print(message, flush=True)


def clean_name(text, fallback):
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', ' ', str(text or ''))
    text = re.sub(r'\s+', ' ', text).strip(' .')
    return text[:48] or fallback


def extract_urls(text):
    urls = re.findall(r'https?://[^\s\u3000<>"\']+', text)
    return [url.rstrip('.,;:!?，。；：！？、）》」』') for url in urls]


def pick_image_url(image):
    for key in ('watermark_free_download_url_list', 'url_list'):
        for url in image.get(key) or []:
            if isinstance(url, str) and url.startswith('https://'):
                host = (urlsplit(url).hostname or '').lower()
                if host.endswith(IMAGE_HOSTS):
                    return url
    return ''


def suffix_for(url):
    suffix = Path(urlsplit(url).path).suffix.lower()
    return '.jpg' if suffix == '.jpeg' else (suffix if suffix in IMAGE_SUFFIX else '.webp')


def fetch_bytes(session, url):
    last = None
    for attempt in range(4):
        try:
            response = session.get(url, headers=HEADERS, timeout=30)
            if response.status_code == 200 and response.content:
                return response.content
            last = f'HTTP {response.status_code}'
        except requests.RequestException as error:
            last = repr(error)
        time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(last)


def valid_image(path):
    try:
        with Image.open(path) as image:
            image.verify()
        return True
    except (OSError, ValueError):
        return False


def project_record(path, subfolder):
    if path.is_relative_to(ROOT):
        path = DATA / subfolder / path.relative_to(ROOT)
    if path.resolve() != path:
        raise ValueError('下载记录位置无效。')
    return path


def save_image(session, url, path, metadata):
    if path.is_file() and path.stat().st_size > 0 and valid_image(path):
        return 'existing'
    data = fetch_bytes(session, url)
    with Image.open(io.BytesIO(data)) as image:
        image.verify()
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_name(path.name + '.tmp')
    staged.write_bytes(data)
    staged.replace(path)
    sidecar = project_record(path.with_name(path.name + '.json'), '素材记录')
    if not sidecar.is_file():
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        sidecar.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
    return 'downloaded'


class Douyin:
    def __init__(self, headed):
        DEFAULT_PROFILE.mkdir(parents=True, exist_ok=True)
        self.playwright = sync_playwright().start()
        self.context = self.playwright.chromium.launch_persistent_context(
            str(DEFAULT_PROFILE), channel='chrome', headless=not headed,
            args=['--disable-blink-features=AutomationControlled'],
            viewport={'width': 1366, 'height': 900}, locale='zh-CN')
        self.context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        try:
            cdp = self.context.new_cdp_session(self.page)
            cdp.send('Network.enable')
            cdp.send('Network.setCacheDisabled', {'cacheDisabled': True})
        except Exception:
            pass
        self.payloads = []
        self.page.on('response', self.capture)

    def capture(self, response):
        if POST_API not in response.url:
            return
        try:
            data = response.json()
        except Exception:
            return
        if isinstance(data, dict):
            self.payloads.append(data)

    def open(self, url):
        self.payloads.clear()
        self.page.goto(url, wait_until='domcontentloaded', timeout=60000)
        for _ in range(28):
            self.page.wait_for_timeout(250)
            if self.payloads:
                break
            try:
                if self.page.locator('img[src*="aweme-images"]').count():
                    break
            except Exception:
                pass
        self.page.wait_for_timeout(1800)
        return self.page.url

    def items(self):
        merged = {}
        for data in self.payloads:
            for item in data.get('aweme_list') or []:
                identifier = str(item.get('aweme_id') or '')
                if identifier:
                    merged[identifier] = item
        return merged

    def last_has_more(self):
        for data in reversed(self.payloads):
            if 'has_more' in data:
                return bool(data['has_more'])
        return True

    def post_item(self, post_id):
        for data in reversed(self.payloads):
            for item in data.get('aweme_list') or []:
                if str(item.get('aweme_id')) == str(post_id):
                    return item
        return None

    def dom_images(self):
        urls = self.page.eval_on_selector_all(
            'img[src*="aweme-images"]',
            'els => els.map(e => e.currentSrc || e.src)')
        seen, result = set(), []
        for url in urls:
            match = re.search(r'/tos-cn-i-[^/]+/([^~?]+)', url)
            key = match.group(1) if match else url.split('?')[0]
            if key and key not in seen:
                seen.add(key)
                result.append(url)
        return result

    def author_name(self, fallback):
        try:
            text = self.page.eval_on_selector('[data-e2e="user-info"]', 'el => el.innerText') or ''
        except Exception:
            text = ''
        first = next((line.strip() for line in text.splitlines() if line.strip()), '')
        return first or fallback

    def author_sec_uid(self):
        try:
            href = self.page.eval_on_selector(
                '[data-e2e="user-info"] a[href*="/user/"]', 'el => el.getAttribute("href")') or ''
        except Exception:
            href = ''
        match = re.search(r'/user/([A-Za-z0-9_-]+)', href)
        return match.group(1) if match else ''

    def title_desc(self):
        return re.sub(r'\s*-\s*抖音\s*$', '', self.page.title()).strip()

    def date_text(self):
        try:
            content = self.page.eval_on_selector('meta[name="description"]', 'el => el.content') or ''
        except Exception:
            content = ''
        match = re.search(r'(20\d{2})(\d{2})(\d{2})', content)
        return f'{match.group(1)}-{match.group(2)}-{match.group(3)}' if match else ''

    def close(self):
        try:
            self.context.close()
        finally:
            self.playwright.stop()


def parse_target(url):
    match = re.search(r'/(note|video)/(\d{8,})', url)
    if match:
        return match.group(1), match.group(2)
    match = re.search(r'/user/([A-Za-z0-9_-]{10,})', url)
    if match:
        return 'user', match.group(1)
    return None, None


def author_folder(out, nickname, sec_uid):
    name = clean_name(nickname, f'抖音用户_{sec_uid[:8] or "unknown"}')
    folder = out / name
    return folder


def load_manifest(folder):
    path = project_record(folder / '下载记录.json', '下载记录')
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(data, dict) and isinstance(data.get('posts'), dict):
                return data
        except (OSError, ValueError):
            pass
    return {'author': folder.name, 'posts': {}}


def write_manifest(folder, manifest):
    posts = manifest.get('posts') or {}
    manifest['updated'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    path = project_record(folder / '下载记录.json', '下载记录')
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_suffix('.json.tmp')
    staged.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    staged.replace(path)
    rows = sorted(posts.items(), key=lambda pair: pair[1].get('index', 9999))
    lines = [f'# {manifest.get("author") or folder.name} 抖音作品来源', '']
    if manifest.get('profile'):
        lines += [f'抖音主页：{manifest["profile"]}', '']
    lines += ['| 序号 | 类型 | 作品 | 发布 | 图片 | 链接 |',
              '| --- | --- | --- | --- | --- | --- |']
    for post_id, info in rows:
        desc = re.sub(r'\s+', ' ', str(info.get('desc') or ''))[:60].replace('|', ' ')
        lines.append(f'| {info.get("index", 0):02d} | {info.get("type", "图文")} | {desc} | '
                     f'{info.get("date", "")} | {info.get("images", 0)} | {info.get("url", "")} |')
    notes = path.parent if folder.is_relative_to(ROOT / '底片') else folder
    (notes / '抖音作品来源.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def allocate_index(manifest, post_id):
    entry = manifest['posts'].get(post_id)
    if entry and isinstance(entry.get('index'), int):
        return entry
    used = {info.get('index') for info in manifest['posts'].values() if isinstance(info.get('index'), int)}
    index = 1
    while index in used:
        index += 1
    entry = manifest['posts'].setdefault(post_id, {})
    entry['index'] = index
    return entry


def image_tasks(item, video_cover):
    images = item.get('images') or []
    if images:
        return [(number, pick_image_url(image)) for number, image in enumerate(images, 1)]
    if not video_cover:
        return []
    video = item.get('video') or {}
    cover = (video.get('origin_cover') or video.get('cover') or {}).get('url_list') or []
    url = next((entry for entry in cover if isinstance(entry, str) and entry.startswith('https://')), '')
    return [(1, url)] if url else []


def process_post(item, nickname, sec_uid, kind, out, session, dry_run, video_cover):
    post_id = str(item.get('aweme_id'))
    desc = re.sub(r'\s+', ' ', str(item.get('desc') or '')).strip()
    if not re.fullmatch(r'[0-9]{8,}', post_id):
        return {'state': 'skip', 'desc': desc, 'images': 0}
    timestamp = item.get('create_time') or 0
    date = item.get('date_text') or (datetime.fromtimestamp(timestamp).strftime('%Y-%m-%d') if timestamp else '')
    url = f'https://www.douyin.com/{kind}/{post_id}'
    tasks = image_tasks(item, video_cover)
    if not tasks:
        return {'state': 'skip', 'desc': desc, 'images': 0}
    folder = author_folder(out, nickname, sec_uid)
    manifest = load_manifest(folder)
    manifest['author'] = nickname
    manifest['sec_uid'] = sec_uid
    if sec_uid:
        manifest['profile'] = f'https://www.douyin.com/user/{sec_uid}'
    entry = allocate_index(manifest, post_id)
    file_author = entry.get('file_author') or clean_name(nickname, '抖音作品')
    entry.update({'file_author': file_author, 'desc': desc, 'date': date, 'images': len(tasks),
                  'type': '图文' if item.get('images') else '视频封面', 'url': url})
    log(f'  {desc or post_id}（{date or "日期未知"}，{len(tasks)} 张）')
    if dry_run:
        return {'state': 'dry', 'desc': desc, 'images': len(tasks)}
    originals = folder / '作品原图'
    image_dir = originals / f'{entry["index"]:02d}-{post_id}'
    image_dir.mkdir(parents=True, exist_ok=True)
    added = existing = failed = 0
    def work(task):
        number, image_url = task
        if not image_url:
            return 'failed'
        suffix = suffix_for(image_url)
        label = '图文' if item.get('images') else '视频封面'
        name = f'{entry["index"]:02d}-{file_author}-{label}-{post_id}-{number:02d}{suffix}'
        metadata = {'source': url, 'author': nickname, 'caption': desc, 'note_id': post_id,
                    'published': date, 'image_index': number}
        legacy = originals / name
        return save_image(session, image_url, legacy if legacy.is_file() else image_dir / name, metadata)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for result in pool.map(work, tasks):
            if result == 'downloaded':
                added += 1
            elif result == 'existing':
                existing += 1
            else:
                failed += 1
    write_manifest(folder, manifest)
    return {'state': 'done', 'desc': desc, 'added': added, 'existing': existing, 'failed': failed}


def crawl_profile(browser, sec_uid, limit):
    browser.open(f'https://www.douyin.com/user/{sec_uid}')
    items = {}
    stale = 0
    for _ in range(80):
        current = browser.items()
        fresh = len(current) - len(items)
        items.update(current)
        if limit and len(items) >= limit:
            break
        if not browser.last_has_more():
            break
        if fresh == 0:
            stale += 1
            if stale >= 4:
                break
        else:
            stale = 0
        browser.page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
        browser.page.mouse.wheel(0, 2500)
        browser.page.wait_for_timeout(1800)
    ordered = list(items.values())
    return ordered[:limit] if limit else ordered


def crawl_post(browser, post_id):
    item = browser.post_item(post_id)
    if item:
        return item
    urls = browser.dom_images()
    if not urls:
        return None
    nickname = browser.author_name('')
    return {
        'aweme_id': post_id, 'desc': browser.title_desc(), 'create_time': 0,
        'date_text': browser.date_text(),
        'author': {'nickname': nickname, 'sec_uid': browser.author_sec_uid()},
        'images': [{'url_list': [url]} for url in urls],
    }


def main():
    parser = argparse.ArgumentParser(description='批量下载抖音图文照片到待审查原图。')
    parser.add_argument('urls', nargs='*', help='作品链接、分享文案、短链或博主主页链接')
    parser.add_argument('--links', help='从文本文件读取链接（可含分享文案）')
    parser.add_argument('--out', default=str(DEFAULT_OUT), help='保存目录，默认 待审查原图/抖音')
    parser.add_argument('--limit', type=int, default=0, help='主页模式下最多下载的作品数，0 为全部')
    parser.add_argument('--headed', action='store_true', help='显示浏览器，便于登录或完成验证')
    parser.add_argument('--login', action='store_true', help='打开抖音首页，等待扫码登录并保存登录状态')
    parser.add_argument('--login-timeout', type=int, default=300, help='等待扫码登录的秒数，默认 300')
    parser.add_argument('--video-cover', action='store_true', help='视频作品也保存一张封面（默认只下图文照片）')
    parser.add_argument('--dry-run', action='store_true', help='只列出作品和图片数，不下载')
    args = parser.parse_args()

    text = ' '.join(args.urls)
    if args.links:
        text += ' ' + Path(args.links).read_text(encoding='utf-8', errors='replace')
    urls = list(dict.fromkeys(extract_urls(text)))
    if not urls and not args.login:
        parser.error('请提供至少一个抖音链接，或用 --links 指向链接文本。')

    out = Path(args.out).resolve()
    if out.resolve().is_relative_to((ROOT / '底片').resolve()):
        parser.error('底片目录只放图片和视频，不写 JSON；请使用 抖音收藏到底片.py。')
    session = requests.Session()
    browser = Douyin(args.headed or args.login)
    failures = []
    summary = {'posts': 0, 'added': 0, 'existing': 0, 'failed': 0, 'skip': 0}
    try:
        if args.login:
            browser.open('https://www.douyin.com/')
            for selector in ('[data-e2e="login-button"]', 'button:has-text("登录")'):
                try:
                    browser.page.locator(selector).first.click(timeout=2000)
                    break
                except Exception:
                    pass
            log('请在弹出的 Chrome 窗口里扫码登录抖音，登录成功会自动继续…')
            deadline = time.time() + args.login_timeout
            logged = False
            while time.time() < deadline:
                names = {cookie['name'] for cookie in browser.context.cookies()}
                if {'sessionid', 'sessionid_ss', 'sid_tt', 'uid_tt'} & names:
                    logged = True
                    break
                browser.page.wait_for_timeout(1500)
            if not logged:
                log('等待登录超时。可重新运行 --login 再试。')
                return 1
            browser.page.wait_for_timeout(1500)
            try:
                browser.page.goto('https://www.douyin.com/user/self', wait_until='domcontentloaded', timeout=60000)
                browser.page.wait_for_timeout(4000)
            except Exception:
                pass
            nickname = re.sub(r'的抖音.*$', '', browser.page.title()).strip()
            log(f'登录成功：{nickname or "已登录"}')
            return 0
        for source in urls:
            log(f'== {source}')
            try:
                final = browser.open(source)
                kind, key = parse_target(final)
                if not kind:
                    log('  无法识别链接类型，已跳过。')
                    failures.append((source, 'unrecognized url'))
                    continue
                if kind == 'user':
                    items = crawl_profile(browser, key, args.limit)
                    nickname = ''
                    for item in items:
                        nickname = (item.get('author') or {}).get('nickname') or nickname
                    if not nickname:
                        nickname = browser.author_name(f'抖音用户_{key[:8]}')
                    log(f'  博主：{nickname}，读取到 {len(items)} 个作品')
                    if not items:
                        log('  没有读取到作品。若页面要求登录或验证，请用 --headed 运行并完成一次验证。')
                else:
                    item = crawl_post(browser, key)
                    items = [item] if item else []
                    nickname = ((item or {}).get('author') or {}).get('nickname') or browser.author_name('')
                    log(f'  博主：{nickname or "未知"}')
                    if not items:
                        log('  没有读取到图片。若页面要求登录或验证，请用 --headed 运行并完成一次验证。')
                for item in items:
                    item_kind = 'note' if (item.get('images') or []) else 'video'
                    result = process_post(item, nickname, key if kind == 'user' else
                                          (item.get('author') or {}).get('sec_uid', ''),
                                          item_kind, out, session, args.dry_run, args.video_cover)
                    if result['state'] == 'skip':
                        summary['skip'] += 1
                    else:
                        summary['posts'] += 1
                        if result['state'] == 'done':
                            summary['added'] += result['added']
                            summary['existing'] += result['existing']
                            summary['failed'] += result['failed']
                    if not args.dry_run:
                        time.sleep(0.5)
            except Exception as error:
                log(f'  出错：{error!r}')
                failures.append((source, repr(error)))
    finally:
        browser.close()

    log('')
    log(f'作品 {summary["posts"]} 个，新增 {summary["added"]} 张，已存在 {summary["existing"]} 张，'
        f'模板不适用 {summary["skip"]} 个，失败 {summary["failed"] + len(failures)} 项')
    log(f'保存目录：{out}')
    return 1 if failures or summary['failed'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
