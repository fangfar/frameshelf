import argparse
import hashlib
import io
import json
import re
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from PIL import Image, ImageOps

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except AttributeError:
    pass

ROOT = Path(__file__).resolve().parent
DATA = ROOT / '工作台数据'
CATALOG = DATA / '素材索引' / 'posewear-index.json'
METADATA = DATA / '素材记录'
LIBRARY = ROOT / ('参考库' if (ROOT / '参考库').is_dir() and not (ROOT / '素材库').is_dir() else '素材库')
PENDING = LIBRARY / '待分类'
KINDS = {
    'pose': ('姿势资产/姿势', '姿势'),
    'costume': ('服饰', '服饰'),
}
LABELS = {'pose': '姿势线稿', 'costume': '写实服饰'}
SUFFIX = {'.png': 'PNG', '.webp': 'WEBP', '.jpg': 'JPEG', '.jpeg': 'JPEG'}
HEADERS = {'User-Agent': 'Mozilla/5.0'}
OPENER = build_opener()


def clean_title(text):
    text = re.sub(r'[^\w\u3000-\u303f·・（）() -]', ' ', text)
    return re.sub(r'\s+', ' ', text).strip()


def folder_name(kind, row):
    title, code = clean_title(row[1]) or row[0], row[3]
    if kind == 'pose':
        name = f'{title} {code}'
    else:
        name = f'{clean_title(row[2])}写实穿搭·{title} {code}'
    return name[:80].rstrip(' .')


def norm(text):
    return re.sub(r'[\W_]+', '', text).casefold()


def existing_folders():
    by_source, by_name, approved = {}, {}, {}
    for category in dict.fromkeys(folder for folder, _ in KINDS.values()):
        base = LIBRARY / category
        if not base.is_dir():
            continue
        for folder in base.glob('*/*'):
            if not folder.is_dir():
                continue
            by_name[(category, norm(folder.name))] = folder
            for sidecar in (METADATA / folder.relative_to(ROOT)).glob('*.json'):
                try:
                    record = json.loads(sidecar.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    continue
                asset = folder / sidecar.with_suffix('').name
                if record.get('download_url') and asset.is_file():
                    approved[record['download_url']] = asset
                match = re.search(r'#(pose|costume)/([A-Za-z0-9_-]+)', str(record.get('source', '')))
                if match:
                    by_source[(match.group(1), match.group(2))] = folder
    return by_source, by_name, approved


def pixel_digest(data):
    with Image.open(io.BytesIO(data)) as image:
        sample = ImageOps.exif_transpose(image).convert('L').resize((48, 48), Image.Resampling.BILINEAR)
        return hashlib.sha1(sample.tobytes()).hexdigest()


def folder_digests(folder):
    digests = set()
    if folder.is_dir():
        for file in folder.iterdir():
            if file.is_file() and file.suffix.lower() in SUFFIX:
                try:
                    digests.add(pixel_digest(file.read_bytes()))
                except (OSError, ValueError):
                    continue
    return digests


def fetch(url):
    last = None
    for attempt in range(4):
        try:
            with OPENER.open(Request(url, headers=HEADERS), timeout=30) as response:
                data = response.read()
                mime = response.headers.get_content_type()
            if not data:
                raise ValueError('empty response')
            if mime and not mime.startswith(('image/', 'application/octet-stream')):
                raise ValueError(f'unexpected content type {mime}')
            return data
        except (HTTPError, URLError, HTTPException, TimeoutError, OSError, ValueError) as error:
            last = error
            time.sleep(1.5 * (attempt + 1))
    raise last


def build_tasks(catalog, wanted, limit=None, inventory=None):
    by_source, by_name, approved = inventory if inventory is not None else existing_folders()
    tasks = []
    for kind in wanted:
        dest_category, sidecar_category = KINDS[kind]
        for row in catalog[kind]:
            name = folder_name(kind, row)
            folder = by_source.get((kind, row[0])) or by_name.get((dest_category, norm(name))) or (LIBRARY / dest_category / row[2] / name)
            for angle_zh, angle_en, url in row[8]:
                suffix = Path(urlsplit(url).path).suffix.lower()
                if suffix not in SUFFIX:
                    raise ValueError(f'unsupported image suffix: {url}')
                filename = f'参考-{hashlib.sha1(url.encode()).hexdigest()[:8]}{suffix}'
                existing = approved.get(url, folder / filename)
                pending = not existing.is_file()
                file = PENDING / kind / row[0] / filename if pending else existing
                if file.resolve() != file or not file.is_relative_to(PENDING if pending else LIBRARY):
                    raise ValueError(f'无效的素材路径：{file}')
                zh = f'{row[6]}，{angle_zh}' if angle_zh else row[6]
                en = f'{row[7]}, {angle_en}' if angle_en else row[7]
                tasks.append({
                    'kind': kind, 'group': row[0], 'name': folder.name, 'url': url, 'file': file,
                    'sidecar': {'name': folder.name, 'category': sidecar_category, 'adult': bool(row[9]), 'zh': zh, 'en': en,
                                'download_url': url,
                                'source': f'https://posewear.pages.dev/#{kind}/{row[0]}'},
                })
    if limit:
        tasks = tasks[:limit]
    return tasks


def process(task, baseline):
    file = task['file']
    if not file.is_relative_to(PENDING):
        return task, 'existing', 0
    file.parent.mkdir(parents=True, exist_ok=True)
    status = 'existing'
    if not valid(file):
        data = fetch(task['url'])
        with Image.open(io.BytesIO(data)) as image:
            image.verify()
        if baseline and pixel_digest(data) in baseline:
            return task, 'duplicate', 0
        status = 'downloaded'
    sidecar = METADATA / file.with_name(file.name + '.json').relative_to(ROOT)
    if sidecar.resolve() != sidecar:
        raise ValueError('下载记录位置无效。')
    text = json.dumps(task['sidecar'], ensure_ascii=False, indent=2)
    if not sidecar.is_file() or status == 'downloaded':
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        metadata = sidecar.with_suffix('.json.tmp')
        metadata.write_text(text, encoding='utf-8')
        metadata.replace(sidecar)
    if status == 'downloaded':
        staged = file.with_suffix(file.suffix + '.tmp')
        staged.write_bytes(data)
        staged.replace(file)
    return task, status, file.stat().st_size if status == 'downloaded' else 0


def valid(file):
    try:
        with Image.open(file) as image:
            return image.size[0] >= 16 and image.size[1] >= 16
    except (OSError, ValueError):
        return False


def run(tasks, workers, dedupe=True):
    baselines = {}
    for task in tasks:
        folder = task['file'].parent
        if folder not in baselines:
            baselines[folder] = set()
    if dedupe:
        for folder in baselines:
            if folder.is_dir():
                baselines[folder] = folder_digests(folder)
    counts = Counter()
    done = 0
    total_bytes = 0
    failures = []
    lock = threading.Lock()
    start = time.time()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(process, task, baselines[task['file'].parent]): task for task in tasks}
        for future in as_completed(futures):
            task = futures[future]
            try:
                _, status, size = future.result()
            except Exception as error:
                failures.append((task['url'], repr(error)))
                status = 'failed'
            with lock:
                counts[status] += 1
                done += 1
                total_bytes += size
                if done % 200 == 0 or done == len(tasks):
                    rate = done / max(time.time() - start, 1)
                    print(f'  进度 {done}/{len(tasks)}  下载/已存在/去重 {counts["downloaded"]}/{counts["existing"]}/{counts["duplicate"]}'
                          f'  失败 {len(failures)}  {rate:.1f} 张/秒', flush=True)
    return counts, failures, total_bytes


def progress_table(catalog):
    print('| 分类 | 已入库 | 待分类 | 未下载 |')
    print('|---|---:|---:|---:|')
    inventory = existing_folders()
    for kind in KINDS:
        tasks = build_tasks(catalog, (kind,), inventory=inventory)
        pending = sum(task['file'].is_relative_to(PENDING) and task['file'].is_file() for task in tasks)
        approved = sum(not task['file'].is_relative_to(PENDING) for task in tasks)
        print(f'| {LABELS[kind]} | {approved:,} | {pending:,} | {len(tasks) - approved - pending:,} |')


def main():
    parser = argparse.ArgumentParser(description='把新增 PoseWear 在线素材批量下载到待分类。')
    parser.add_argument('--types', default='pose,costume', help='逗号分隔：pose,costume')
    parser.add_argument('--workers', type=int, default=12)
    parser.add_argument('--limit', type=int, help='只处理前 N 张，用于试跑')
    parser.add_argument('--no-dedupe', action='store_true', help='不跳过与已有文件同像素的图片')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    wanted = [part.strip() for part in args.types.split(',') if part.strip()]
    invalid = [kind for kind in wanted if kind not in KINDS]
    if invalid:
        parser.error(f'未知分类：{", ".join(invalid)}')
    catalog = json.loads(CATALOG.read_text(encoding='utf-8'))
    tasks = build_tasks(catalog, wanted, args.limit)
    if args.dry_run:
        for kind in wanted:
            kind_tasks = [task for task in tasks if task['kind'] == kind]
            folders = {task['file'].parent for task in kind_tasks}
            print(f'{LABELS[kind]}：{len(kind_tasks)} 张 / {len(folders)} 组')
        for task in tasks[:6]:
            print(f'  {task["url"]}\n    → {task["file"]}')
        return 0
    print(f'待处理 {len(tasks)} 张，并发 {args.workers}', flush=True)
    counts, failures, total_bytes = run(tasks, args.workers, dedupe=not args.no_dedupe)
    print(f'完成：下载 {counts["downloaded"]}，已存在 {counts["existing"]}，去重 {counts["duplicate"]}，'
          f'失败 {len(failures)}，新增 {total_bytes / 1048576:.1f} MB', flush=True)
    if failures:
        for url, error in failures[:20]:
            print(f'  失败：{url} {error}', flush=True)
    print()
    progress_table(catalog)
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
