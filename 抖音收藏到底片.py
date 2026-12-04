import argparse
import io
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import requests
from PIL import Image
from playwright.sync_api import sync_playwright
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except AttributeError:
    pass

ROOT = Path(__file__).resolve().parent
spec = spec_from_loader('douyin_download', SourceFileLoader('douyin_download', str(ROOT / '抖音下载.py')))
dy = module_from_spec(spec)
spec.loader.exec_module(dy)

OUT = ROOT / '底片'
MANIFEST = dy.DATA / '下载记录' / '底片下载记录.json'
UA = dy.USER_AGENT
HEADERS = dy.HEADERS


def log(message):
    print(message, flush=True)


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


def dom_images(page):
    urls = page.eval_on_selector_all(
        'img[src*="aweme-images"]',
        'els => els.map(e => e.currentSrc || e.src)')
    seen, result = set(), []
    for url in urls:
        host = (urlsplit(url).hostname or '').lower()
        if not host.endswith(('.douyinpic.com', '.byteimg.com')):
            continue
        match = re.search(r'/tos-cn-i-[^/]+/([^~?]+)', url)
        key = match.group(1) if match else url.split('?')[0]
        if key not in seen:
            seen.add(key)
            result.append(url)
    return result


def dom_video(page):
    for _ in range(10):
        videos = page.eval_on_selector_all(
            'video',
            'els => els.map(e => ({src: e.currentSrc || e.src, w: e.videoWidth, h: e.videoHeight}))')
        for video in videos:
            src = video.get('src') or ''
            if src.startswith('https://') and 'douyinvod.com' in src:
                return src
        try:
            page.evaluate('document.querySelector("video") && document.querySelector("video").play().catch(() => {})')
        except Exception:
            pass
        page.wait_for_timeout(1000)
    return ''


def download(session, context, url, path, is_video):
    if path.is_file() and path.stat().st_size > 0:
        if is_video or dy.valid_image(path):
            return 'existing'
    try:
        data = dy.fetch_bytes(session, url)
    except Exception:
        response = context.request.get(url, headers=HEADERS, timeout=120)
        if not response.ok:
            raise RuntimeError(f'HTTP {response.status}')
        data = response.body()
    if is_video:
        if len(data) < 10000 or b'ftyp' not in data[:64]:
            raise ValueError('视频数据不完整')
    else:
        with Image.open(io.BytesIO(data)) as image:
            image.verify()
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_name(path.name + '.tmp')
    staged.write_bytes(data)
    staged.replace(path)
    return 'downloaded'


def load_manifest():
    if MANIFEST.is_file():
        try:
            data = json.loads(MANIFEST.read_text(encoding='utf-8'))
            if isinstance(data, dict) and isinstance(data.get('works'), dict):
                return data
        except (OSError, ValueError):
            pass
    return {'works': {}}


def save_manifest(manifest):
    manifest['updated'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    if MANIFEST.resolve() != MANIFEST:
        raise ValueError('底片下载记录位置无效。')
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    staged = MANIFEST.with_name(MANIFEST.name + '.tmp')
    staged.write_bytes(json.dumps(manifest, ensure_ascii=False, indent=2).encode('utf-8', 'replace'))
    staged.replace(MANIFEST)


def process(page, context, session, manifest, url, dry_run, per_work=False):
    page.goto(url, wait_until='domcontentloaded', timeout=60000)
    page.wait_for_timeout(5000)
    if '/video/' in url:
        page.wait_for_timeout(1000)
    author_meta, date, _ = meta_info(page)
    author = safe_text(author_meta or dom_author(page) or '未知作者')
    title = safe_text(page_title(page) or '未命名')
    post_id = re.search(r'/(?:note|video)/(\d+)', url).group(1)
    images = dom_images(page) if '/note/' in url else []
    video = '' if images else dom_video(page)
    kind = '图文' if images else ('视频' if video else '')
    if not kind:
        return {'state': 'failed', 'reason': '没有找到图片或视频', 'author': author}
    author_dir = OUT / dy.clean_name(author, '未知作者')
    base = f'{dy.clean_name(title.replace("#", " "), post_id)[:40]}_{post_id}'
    if per_work:
        label = dy.clean_name(f'{date}_{title.replace("#", " ")}' if date else title.replace('#', ' '), post_id)[:40]
        target_dir = author_dir / f'{label}_{post_id}'
    else:
        target_dir = author_dir
    files = []
    if kind == '图文':
        for index, image_url in enumerate(images, 1):
            suffix = dy.suffix_for(image_url)
            name = f'image_{index:02d}{suffix}' if per_work else f'image_{base}_{index:02d}{suffix}'
            path = target_dir / name
            if not dry_run:
                download(session, context, image_url, path, False)
            files.append(path)
    else:
        name = 'video.mp4' if per_work else f'video_{base}.mp4'
        path = target_dir / name
        if not dry_run:
            download(session, context, video, path, True)
        files.append(path)
    result = {'state': 'done', 'author': author, 'title': title, 'date': date, 'type': kind,
              'count': len(files), 'dir': target_dir}
    if not dry_run:
        entry = manifest['works'].setdefault(post_id, {})
        entry.update({'url': url, 'author': author, 'title': title, 'date': date, 'type': kind,
                      'folder': target_dir.relative_to(ROOT).as_posix(),
                      'files': [path.relative_to(ROOT).as_posix() for path in files]})
        save_manifest(manifest)
    return result


def main():
    global MANIFEST
    parser = argparse.ArgumentParser(description='把抖音收藏或点赞的图片和视频存到底片，按作者分文件夹。')
    parser.add_argument('urls', nargs='*', help='作品链接')
    parser.add_argument('--links', help='链接文本文件')
    parser.add_argument('--record', default='工作台数据/下载记录/底片下载记录.json',
                        help='下载记录 JSON 路径，必须位于 工作台数据/ 下')
    parser.add_argument('--per-work', action='store_true', help='在作者文件夹下再按作品建子文件夹')
    parser.add_argument('--latest', action='store_true', help='只处理记录里没有的最新作品，遇到已记录作品即停')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    record = Path(args.record)
    if not record.is_absolute():
        record = ROOT / record
    if not record.resolve().is_relative_to((ROOT / '工作台数据').resolve()):
        parser.error('下载记录 JSON 必须放在 工作台数据/ 下。')
    MANIFEST = record
    text = ' '.join(args.urls)
    if args.links:
        text += ' ' + Path(args.links).read_text(encoding='utf-8', errors='replace')
    urls = list(dict.fromkeys(dy.extract_urls(text)))
    if not urls:
        parser.error('请提供作品的链接，或用 --links 指向链接文件。')
    if args.latest:
        existing = set((load_manifest().get('works') or {}).keys())
        selected = []
        for url in urls:
            match = re.search(r'/(?:note|video)/(\d+)', url)
            if match and match.group(1) in existing:
                break
            selected.append(url)
        urls = selected
        if not urls:
            log('没有新的点赞作品。')
            return 0
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest()
    session = requests.Session()
    playwright = sync_playwright().start()
    browser = playwright.chromium.launch(channel='chrome', headless=True)
    context = browser.new_context(user_agent=UA, viewport={'width': 1366, 'height': 900},
                                  service_workers='block', locale='zh-CN')
    context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
    page = context.new_page()
    summary = {'done': 0, 'files': 0, 'failed': 0}
    authors = {}
    try:
        for url in urls:
            log(f'== {url}')
            try:
                result = process(page, context, session, manifest, url, args.dry_run, args.per_work)
            except Exception as error:
                log(f'  失败：{error!r}')
                summary['failed'] += 1
                continue
            if result['state'] == 'failed':
                log(f'  失败：{result.get("reason")}')
                summary['failed'] += 1
                continue
            summary['done'] += 1
            summary['files'] += result['count']
            authors[result['author']] = authors.get(result['author'], 0) + result['count']
            log(f'  {result["author"]}｜{result["title"][:40]}｜{result["type"]} {result["count"]} 个｜'
                f'{result["dir"].relative_to(OUT).as_posix()}')
            if not args.dry_run:
                time.sleep(0.4)
    finally:
        context.close()
        browser.close()
        playwright.stop()
    log('')
    log(f'完成 {summary["done"]} 个作品，{summary["files"]} 个文件，失败 {summary["failed"]} 个')
    for author, count in sorted(authors.items(), key=lambda pair: (-pair[1], pair[0])):
        log(f'  {author}：{count} 个文件')
    log(f'保存目录：{OUT}')
    log(f'记录文件：{MANIFEST}（在底片之外）')
    return 1 if summary['failed'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
