import argparse
import base64
import hashlib
import io
import json
import os
import re
import socket
import sys
import webbrowser
from collections import OrderedDict, defaultdict
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile
from threading import BoundedSemaphore, Lock, Timer
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4
from zipfile import ZipFile

from PIL import Image, ImageOps


WEB = Path(__file__).resolve().parent / '工作台'
ROOT = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else WEB.parent
DATA = ROOT / '工作台数据'
METADATA = DATA / '素材记录'
INDEX_DATA = DATA / '素材索引'
LINEAGE = DATA / '照片来历.json'
OUTPUT = '工作台成图'
ORIGINAL = '待审查原图'
NEGATIVES = '底片'
FINAL = '成图'
TRASH = '待清理'
PENDING = '待分类'
MOOD = '氛围感'
LEGACY_MOOD = ('场景', '光影与质感', '构图', '表情', '底图', '光影', '质感')
CATEGORIES = ('人脸', '服饰', '整图参考', MOOD)
POSE_CATEGORIES = ('姿势',)
SECTIONED = {'姿势': 'pose', '服饰': 'costume'}
ASSET_GROUPS = {
    '人物资产': ('人脸',),
    '姿势资产': POSE_CATEGORIES,
    MOOD: (MOOD,),
    '服饰': ('服饰',),
}
VIEWS = {kind: f'{group}/{kind}' for group, kinds in ASSET_GROUPS.items() for kind in kinds}
VIEWS.update({'服饰': '服饰', MOOD: MOOD})
CHARACTER_VIEWS = ('正脸', '正面整体', '侧面整体', '背面整体')
IMPORT_FORMATS = {'PNG': '.png', 'JPEG': '.jpg', 'WEBP': '.webp'}
ORIGINAL_FORMATS = {**IMPORT_FORMATS, 'GIF': '.gif', 'BMP': '.bmp', 'TIFF': '.tiff', 'AVIF': '.avif'}
WORKFLOW = {'original': ORIGINAL, 'draft': OUTPUT, 'negatives': NEGATIVES}
PHOTO_ROOTS = (ORIGINAL, NEGATIVES, OUTPUT, FINAL, TRASH)
LIMIT = 30 * 1024 * 1024
ARCHIVE_LOCK = Lock()

LIBRARY = '参考库' if (ROOT / '参考库').is_dir() and not (ROOT / '素材库').is_dir() else '素材库'
UNIQUE_PATH = (FINAL, '独有照片')
RECORDS = DATA / '审核记录'
RECORD_FILE = '记录.json'
EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp', '.tif', '.tiff', '.avif'}
VIDEO_EXTENSION = '.mp4'
VIDEO_MIME_TYPES = {VIDEO_EXTENSION: 'video/mp4', '.m4v': 'video/mp4', '.webm': 'video/webm',
                    '.mov': 'video/quicktime', '.ogv': 'video/ogg'}
MEDIA_SESSIONS = OrderedDict()
MEDIA_SESSION_LOCK = Lock()
MEDIA_DOWNLOAD_LOCK = Lock()
MEDIA_PREVIEW_SLOTS = BoundedSemaphore(4)
MEDIA_SESSION_SECONDS = 30 * 60
MEDIA_SESSION_LIMIT = 12
FILTERS = ('全部图片', '未审查', '已评分', '待删除', '待复核', '待改名', '有库外原图', '无匹配原图',
           '待生成素材', '已生成素材')
MATERIAL_KINDS = ('姿势', '服饰', '人脸', MOOD)
OFFLINE_PORTRAITS = ROOT / LIBRARY / VIEWS['人脸'] / '离线人像'
PENDING_DIR = ROOT / LIBRARY / PENDING


def canonical_category(category):
    return MOOD if category in LEGACY_MOOD else category


def files_under(root, *, include_directories=False):
    if root.resolve() != root:
        return
    pending = [(root, '')]
    while pending:
        directory, prefix = pending.pop()
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if entry.is_symlink() or entry.is_junction():
                        continue
                    relative = prefix + entry.name
                    if entry.is_dir(follow_symlinks=False):
                        if include_directories:
                            yield relative, entry
                        pending.append((entry.path, relative + '/'))
                    elif entry.is_file(follow_symlinks=False):
                        yield relative, entry
        except (FileNotFoundError, NotADirectoryError, PermissionError):
            continue


def photo_paths(root):
    return (relative for relative, _ in files_under(root) if os.path.splitext(relative)[1].lower() in EXTENSIONS)


def workflow_paths(folder):
    if folder != ROOT / NEGATIVES:
        return photo_paths(folder)
    extensions = EXTENSIONS | VIDEO_MIME_TYPES.keys()
    return (relative for relative, _ in files_under(folder)
            if os.path.splitext(relative)[1].lower() in extensions)


def photo_file_info(stat):
    return {'modified': stat.st_mtime_ns // 1000,
            'created': getattr(stat, 'st_birthtime_ns', stat.st_ctime_ns) // 1000,
            'size': stat.st_size}


def folder_tree_data(folders, base=ROOT):
    names = sorted(folders, key=str.casefold)
    info = {}
    for name in names:
        try:
            info[name] = photo_file_info((base / name).stat())
        except (FileNotFoundError, NotADirectoryError, PermissionError):
            continue
    return {'folders': names, 'folderInfo': info}


def file_name_order(name):
    return tuple(int(part) if index % 2 else part
                 for index, part in enumerate(re.split(r'([0-9]+)', name.casefold())))


def sort_photo_paths(paths, folder, order):
    field, _, direction = order.partition('-')
    if field not in ('name', 'modified', 'created', 'size', 'type') or direction not in ('asc', 'desc'):
        return paths
    entries = []
    for relative in paths:
        path = folder / relative
        name_key = (file_name_order(path.name), str(relative).casefold())
        if field == 'name':
            entries.append((name_key, relative))
        elif field == 'type':
            entries.append(((path.suffix.casefold(), *name_key), relative))
        else:
            try:
                value = photo_file_info(path.stat())[field]
            except FileNotFoundError:
                continue
            entries.append(((-value if direction == 'desc' else value, *name_key), relative))
    reverse = field in ('name', 'type') and direction == 'desc'
    return [relative for _, relative in sorted(entries, key=lambda entry: entry[0], reverse=reverse)]



def folder_prefixes(query):
    return tuple(folder.rstrip('/') + '/' for folder in query.get('folder', []) if folder.rstrip('/'))


def directory_tree(root):
    return folder_tree_data(f'{root}/{relative}' for relative, entry in
                            files_under(ROOT / root, include_directories=True)
                            if entry.is_dir(follow_symlinks=False))


def photo_groups(root, paths=None):
    images = defaultdict(list)
    for relative in photo_paths(root) if paths is None else paths:
        if not relative.startswith('/'.join(UNIQUE_PATH) + '/'):
            path = root / relative
            images[path.stat().st_size].append(relative)

    groups = {}
    for candidates in images.values():
        if not any(path.startswith(LIBRARY + '/') for path in candidates):
            continue
        identical = defaultdict(list)
        for path in sorted(candidates):
            with (root / path).open('rb') as file:
                identical[hashlib.file_digest(file, 'sha256').digest()].append(path)
        for copies in identical.values():
            for path in copies:
                if path.startswith(LIBRARY + '/'):
                    groups[path] = tuple(copies)
    return groups


def matches(record, mode, has_source):
    return {
        '全部图片': True,
        '未审查': not record,
        '已评分': bool(record.get('stars')),
        '待删除': bool(record.get('delete')),
        '待复核': bool(record.get('delete_review')),
        '待改名': bool(record.get('rename')),
        '有库外原图': has_source,
        '无匹配原图': not has_source,
    }[mode]


def load_records(directory):
    records = {}
    for relative, entry in files_under(directory):
        if entry.name != RECORD_FILE:
            continue
        try:
            entries = entry_json(entry)
        except FileNotFoundError:
            continue
        prefix = relative[:-len(RECORD_FILE)]
        for name, record in validate_records(entry.path, entries).items():
            records[prefix + name] = record
    return records


def validate_records(path, entries):
    if not isinstance(entries, dict) or any(
            Path(name).name != name or name in ('.', '..') or not isinstance(record, dict)
            for name, record in entries.items()):
        raise ValueError(f'无法读取审查记录：{path}')
    return entries


def save_records(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(records, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def search_labels(root):
    library = root / LIBRARY
    labels = {}
    index = library / '底图索引.md'
    if index.is_file():
        for name, path, terms in re.findall(r'^\| \[([^\]]+)\]\(<([^>]+)>\) \| ([^|]+) \|$',
                                           index.read_text(encoding='utf-8'), re.MULTILINE):
            asset = (index.parent / path).resolve()
            if asset.is_relative_to(root):
                labels[asset.relative_to(root).as_posix()] = f'{name} {terms}'
    face_index = library / VIEWS['人脸'] / '索引.md'
    if face_index.is_file():
        for name, alias in re.findall(r'^- \[([^\[\]\n]+)（别名：([^）\n]+)）\]',
                                     face_index.read_text(encoding='utf-8'), re.MULTILINE):
            labels[f'{LIBRARY}/{VIEWS["人脸"]}/{name}/'] = alias
    return labels


def url(path, kind='image'):
    return f'/{kind}/' + quote(path)


def index_entries(directory, indexes, photos):
    for file in indexes:
        for line in file.read_text(encoding='utf-8').splitlines():
            if not line.startswith(('| ', '- [')):
                continue
            columns = [part.strip() for part in re.split(r'(?<!\\)\|', line)[1:-1]]
            title = columns[0] if columns else ''
            note = columns[-1] if len(columns) > 1 else ''
            for label, link in re.findall(r'\[([^\]]+)\]\((<[^>]+>|[^)]+)\)', line):
                if '://' in link:
                    continue
                try:
                    path = os.path.relpath(os.path.normpath(file.parent / unquote(link.strip('<>'))), directory).replace('\\', '/')
                except ValueError:
                    continue
                if path in photos:
                    if title.startswith('['):
                        title = re.sub(r'\[([^\]]+)\]\(.+?\)', r'\1', title)
                    yield path, label, title, note


@lru_cache(maxsize=8192)
def cached_json(path, version):
    return json.loads(Path(path).read_bytes())


def entry_json(entry):
    stat = entry.stat(follow_symlinks=False)
    return cached_json(entry.path, (stat.st_ctime_ns, stat.st_mtime_ns, stat.st_size))


@lru_cache(maxsize=1)
def source_sections():
    manifest = INDEX_DATA / 'posewear-index.json'
    data = json.loads(manifest.read_bytes()) if manifest.is_file() else {}
    return {kind: {row[0]: row[2] for row in data.get(key, ()) if row[2]} for kind, key in SECTIONED.items()}


def material_section(kind, name, metadata):
    sections = source_sections()[kind]
    source = urlsplit(metadata.get('source') or '')
    prefix = SECTIONED[kind] + '/'
    if source.hostname == 'posewear.pages.dev' and source.fragment.startswith(prefix):
        section = sections.get(source.fragment[len(prefix):])
        if section:
            return section
    reserved = ('未分组',)
    known = set(sections.values()) | set(reserved)
    if metadata.get('section') in known:
        return metadata['section']
    if kind == '服饰':
        return next((section for section in sorted(known, key=len, reverse=True) if name.startswith(section)), '未分组')
    match = re.search(r'跪立·趴姿|侧坐·鸭子坐|背面坐位|对面坐位|正面位|[站坐蹲]姿|跪立|横躺|侧躺|仰躺|俯卧|仰卧|侧卧|躺卧|蹲坐|抱膝坐|侧坐|鸭子坐|前倾|后仰|扭身', name)
    if match:
        label = match[0]
        if label in known:
            return label
        if label in ('侧坐', '鸭子坐') and '侧坐·鸭子坐' in known:
            return '侧坐·鸭子坐'
        if label in ('蹲坐', '抱膝坐') and '坐姿' in known:
            return '坐姿'
        if '躺卧' in known:
            return '躺卧'
    return '未分组'


@lru_cache(maxsize=1)
def legacy_section_folders():
    file = INDEX_DATA / 'legacy-section-folders.json'
    return json.loads(file.read_bytes()) if file.is_file() else {}


def split_section(kind, parts):
    if kind in SECTIONED and len(parts) >= 3:
        return parts[0], parts[1:]
    return '', parts


def catalog():
    records = load_records(RECORDS / LIBRARY)
    aliases = search_labels(ROOT)
    grouped = defaultdict(list)
    previous_ids = defaultdict(set)
    old_mood_ids = defaultdict(list)
    for old, current in legacy_mood_paths().items():
        old_mood_ids[current].append(old)
    for kind in VIEWS:
        directory = VIEWS[kind]
        category = '整图参考' if kind in POSE_CATEGORIES else kind
        folder = ROOT / LIBRARY / directory
        photos, indexes = {}, []
        sidecars = {relative[:-5]: entry for relative, entry in files_under(METADATA / LIBRARY / directory)
                    if entry.name.endswith('.json')}
        for relative, entry in files_under(folder):
            if entry.name == '索引.md':
                indexes.append(Path(entry.path))
            elif os.path.splitext(entry.name)[1].lower() in EXTENSIONS:
                photos[relative] = entry
        metadata = defaultdict(list)
        for path, label, title, note in index_entries(folder, indexes, photos):
            metadata[path].append((label, title, note))
        for relative in sorted(photos):
            if kind == '人脸' and relative.startswith(OFFLINE_PORTRAITS.name + '/'):
                continue  # This collection uses the titles and prompts in the PoseWear manifest.
            path = f'{LIBRARY}/{directory}/{relative}'
            record = records.get(f'{directory}/{relative}', {})
            if record.get('delete'):
                continue
            section, parts = split_section(kind, relative.split('/'))
            parents = parts[:-1]
            # Shop entries are searchable individually. Other reference folders keep their angles together.
            if parts[0] == 'WEEKEND HUB':
                parents = parts[:2] if len(parts) > 2 else [parts[0], Path(relative).stem]
            entry_parts = parents[:2 if parts[0] == 'WEEKEND HUB' else 1]
            group = '/'.join([LIBRARY, directory, *([section] if section else []), *entry_parts])
            name = parents[1] if parts[0] == 'WEEKEND HUB' and len(parents) > 1 else (parts[0] if len(parts) > 1 else Path(relative).stem)
            entries = metadata[relative]
            description = '；'.join(dict.fromkeys(note for _, _, note in entries if note and not note.startswith('[')))
            terms = ' '.join(value for fields in entries for value in fields)
            marks = ' '.join(label for label, _, _ in entries)
            auxiliary = '多视角' in parts or 'AI' in parts[-1]
            main = not auxiliary and ('主参考' in marks + parts[-1] or '原始穿搭参考' in parts[-1] or '湖边近脸直视' in parts[-1])
            sidecar = sidecars.get(relative)
            custom = {}
            if sidecar is not None:
                try:
                    custom = entry_json(sidecar)
                except FileNotFoundError:
                    continue
            subcategory = kind if kind == MOOD else custom.get('category') or kind
            if subcategory in ('动画服装', '深度姿势'):
                continue
            try:
                file_info = photo_file_info(photos[relative].stat(follow_symlinks=False))
            except FileNotFoundError:
                continue
            image = {
                'id': path, 'name': Path(relative).stem, 'url': url(path), 'thumb': url(path, 'thumb'),
                'description': description, 'stars': record.get('stars', 0), 'auxiliary': auxiliary,
                'main': main, 'adult': custom.get('adult') is True, 'fileInfo': file_info,
                'terms': f'{relative} {terms} {aliases.get(path, "")} {aliases.get(group + "/", "")}',
                'zh': custom.get('zh', ''), 'en': custom.get('en', ''), 'source': custom.get('source', ''),
            }
            old_folder = Path(directory).name
            flat = '/'.join(parts)
            if section:
                old_group = '/'.join([LIBRARY, directory, *entry_parts])
                previous_ids[group + '#' + subcategory].add(old_group + '#' + subcategory)
            if kind == '服饰':
                image['previousId'] = f'{LIBRARY}/人物资产/服饰/{flat}'
            elif kind != MOOD:
                image['previousId'] = f'{LIBRARY}/{old_folder}/{flat}'
            else:
                image['previousIds'] = old_mood_ids[path]
                for old in image['previousIds']:
                    previous_ids[group + '#' + subcategory].add(old.rsplit('/', 1)[0] + '#' + old.split('/')[-3])
            if kind in POSE_CATEGORIES and legacy_pose_folders().get(parts[0]) == kind:
                previous_ids[group + '#' + subcategory].add(f'{LIBRARY}/整图参考/{parts[0]}#{subcategory}')
                image['legacyPoseId'] = f'{LIBRARY}/整图参考/{flat}'
            if section:
                image['previousIds'] = [f'{LIBRARY}/{directory}/{flat}']
                previous_folder = '人物资产/服饰' if kind == '服饰' else old_folder
                previous_ids[group + '#' + subcategory].add('/'.join([LIBRARY, previous_folder, *entry_parts]) + '#' + subcategory)
            if category == '人脸':
                previous = group + '#' + subcategory
                person, _, variant = name.partition('·')
                character = custom.get('character')
                if isinstance(character, str) and character.strip():
                    name = character.strip()
                    group = f'{LIBRARY}/{directory}/{name}'
                elif person and variant and re.search(r'人脸|正面|正脸|侧面|侧脸|半侧|斜视', variant):
                    name = person.strip()
                    group = f'{LIBRARY}/{directory}/{name}'
                    image['name'] = variant.strip()
                angle = custom.get('angle')
                image['angle'] = angle if isinstance(angle, str) and angle.strip() else image['name']
                current = group + '#' + subcategory
                if previous != current:
                    previous_ids[current].add(previous)
                if custom.get('character_view') in CHARACTER_VIEWS:
                    image.update(character_view=custom['character_view'], inferred=custom.get('inferred') is True)
                    image['name'] = custom['character_view']
            previous_folder = '人物资产/服饰' if kind == '服饰' else old_folder
            previous_ids[group + '#' + subcategory].add(
                group.replace(f'{LIBRARY}/{directory}/', f'{LIBRARY}/{previous_folder}/', 1) + '#' + subcategory)
            grouped[(group, category, name, subcategory, section)].append(image)
    result = []
    for (group, category, name, subcategory, section), images in grouped.items():
        images.sort(key=lambda image: (CHARACTER_VIEWS.index(image['character_view']) if 'character_view' in image
                                       else portrait_priority(image['angle']) if category == '人脸' else 0,
                                       not image['main'], image['auxiliary'], -image['stars'], image['id']))
        identifier = group + '#' + subcategory
        item = {'id': identifier, 'category': category, 'name': name, 'subcategory': subcategory,
                'section': section, 'images': images}
        if identifier in previous_ids:
            item['previousIds'] = sorted(previous_ids[identifier])
        result.append(item)
    return result


def portrait_priority(angle):
    if re.search(r'侧脸|侧面|半侧|45\s*[°度]|斜视|低头|俯拍|仰拍', angle):
        return 3
    if re.search(r'近正(?:脸|面)', angle):
        return 2
    if re.search(r'正脸|正面', angle):
        return 0 if '平视' in angle else 1
    return 3


@lru_cache(maxsize=1)
def legacy_mood_paths():
    index = INDEX_DATA / 'legacy-mood-paths.json'
    return json.loads(index.read_bytes()) if index.is_file() else {}


@lru_cache(maxsize=1)
def legacy_pose_folders():
    index = INDEX_DATA / 'legacy-pose-folders.json'
    return json.loads(index.read_bytes()) if index.is_file() else {}


def current_material_path(relative):
    if relative.startswith('参考库/'):
        relative = LIBRARY + relative[len('参考库'):]
    if relative in legacy_mood_paths():
        return legacy_mood_paths()[relative]
    parts = relative.split('/')
    if len(parts) >= 4 and parts[:3] == [LIBRARY, '人物资产', '服饰']:
        parts = [LIBRARY, '服饰', *parts[3:]]
    if len(parts) >= 3 and parts[0] == LIBRARY:
        kind = parts[1]
        if kind == '整图参考':
            kind = legacy_pose_folders().get(parts[2], kind)
        kind = canonical_category(kind)
        if kind in VIEWS:
            parts = [LIBRARY, *VIEWS[kind].split('/'), *parts[2:]]
    for kind in SECTIONED:
        prefix = [LIBRARY, *VIEWS[kind].split('/')]
        if parts[:len(prefix)] == prefix and len(parts) > len(prefix):
            section = legacy_section_folders().get(kind, {}).get(parts[len(prefix)])
            if section:
                parts.insert(len(prefix), section)
            break
    return '/'.join(parts)


def image_path(relative, pending=False, trash=False):
    relative = current_material_path(relative)
    candidate = ROOT / relative
    path = candidate.resolve()
    if path != candidate or path.suffix.lower() not in EXTENSIONS or not path.is_file():
        raise FileNotFoundError(relative)
    folders = tuple(ROOT / folder for folder in (*PHOTO_ROOTS, LIBRARY))
    if path.is_relative_to(ROOT / TRASH) != trash:
        raise FileNotFoundError(relative)
    if path.is_relative_to(PENDING_DIR) != pending or not any(path.is_relative_to(folder) for folder in folders):
        raise FileNotFoundError(relative)
    return path


def negative_video_path(relative):
    path = ROOT / relative
    if (not path.is_relative_to(ROOT / NEGATIVES) or path.suffix.lower() not in VIDEO_MIME_TYPES
            or path.resolve() != path or not path.is_file()):
        raise FileNotFoundError(relative)
    return path


@lru_cache(maxsize=192)
def thumbnail(path, version):
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source)
        image.thumbnail((520, 680))
        buffer = io.BytesIO()
        image.convert('RGB').save(buffer, 'JPEG', quality=83)
        return buffer.getvalue()


def pending_page(page, categories=(), order='', prefixes=()):
    folder = PENDING_DIR
    root = folder.relative_to(ROOT).as_posix()
    paths = sorted(relative for relative in photo_paths(folder)
                   if not prefixes or f'{root}/{relative}'.startswith(prefixes))
    categories = {'姿势' if category == '整图参考' else canonical_category(category)
                  for category in categories if category}
    if categories.difference(VIEWS, ASSET_GROUPS, {'uncategorized'}):
        raise ValueError('待入库筛选分类无效。')
    kinds = {kind for category in categories for kind in ASSET_GROUPS.get(category, (category,))}
    filtered = {}
    if categories:
        for relative in paths:
            details = read_sidecar(folder / relative)
            suggested = details.get('category')
            if suggested == '整图参考':
                suggested = '姿势'
            matches = suggested in kinds or ('uncategorized' in categories and suggested not in VIEWS)
            if matches:
                filtered[relative] = details
        paths = list(filtered)
    paths = sort_photo_paths(paths, folder, order)
    size = 24
    page = min(max(page, 1), max((len(paths) + size - 1) // size, 1))
    items = []
    for relative in paths[(page - 1) * size:page * size]:
        identifier = (folder / relative).relative_to(ROOT).as_posix()
        path = folder / relative
        details = filtered[relative] if categories else read_sidecar(path)
        items.append({'id': identifier, 'name': details.get('name') or (path.parent.name if path.parent != folder else path.stem),
                      'url': url(identifier, 'pending-image'), 'thumb': url(identifier, 'pending-thumb'),
                      **{key: details.get(key, '') for key in
                         ('category', 'zh', 'en', 'source', 'character', 'character_view', 'inferred')}})
    return {'items': items, 'total': len(paths), 'page': page, 'size': size}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def posewear_item(category, identifier):
    catalog = json.loads((INDEX_DATA / 'posewear-index.json').read_text(encoding='utf-8'))
    return next((row for row in catalog.get(category, ()) if row[0] == identifier), None)


def is_adult_source(source):
    link = urlsplit(source)
    identifier = re.fullmatch(r'(pose|costume|portrait)/([A-Za-z0-9_-]+)', link.fragment)
    item = posewear_item(*identifier.groups()) if link.hostname == 'posewear.pages.dev' and identifier else None
    return bool(item and item[9])


def offline_posewear(groups):
    try:
        manifest = json.loads((INDEX_DATA / 'posewear-index.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    images = defaultdict(list)
    sections = {}
    file_info = {}
    for group in groups:
        for image in group['images']:
            source = urlsplit(image['source'])
            match = re.fullmatch(r'(pose|costume)/([A-Za-z0-9_-]+)', source.fragment)
            if source.hostname == 'posewear.pages.dev' and match:
                images[match.groups()].append(image)
                sections[image['id']] = group['section']
                file_info[image['id']] = image['fileInfo']
    portrait_folder = OFFLINE_PORTRAITS.relative_to(ROOT).as_posix()
    deleted = load_records(RECORDS / portrait_folder)
    portraits = set(photo_paths(OFFLINE_PORTRAITS))
    result = {}
    for category, rows in manifest.items():
        if category in ('anime', 'depth'):
            continue
        entries = result[category] = []
        for original in rows:
            row = original.copy()
            candidates = images[(category, row[0])]
            angles = []
            used = set()
            for index, (zh, en, source) in enumerate(row[8]):
                if category == 'portrait':
                    name = f'{row[0]}.png'
                    if name in portraits and not deleted.get(name, {}).get('delete'):
                        path = f'{portrait_folder}/{name}'
                        try:
                            file_info[path] = photo_file_info((ROOT / path).stat())
                        except FileNotFoundError:
                            continue
                        angles.append([zh, en, path, index])
                    continue
                stem = '参考-' + hashlib.sha1(source.encode()).hexdigest()[:8]
                found = next((image for image in candidates if image['name'] == stem), None)
                if not found:
                    found = next((image for image in candidates if image['id'] not in used and
                                  (len(row[8]) == 1 or zh and (zh in image['name'] or image['zh'].endswith('，' + zh)))), None)
                if found:
                    used.add(found['id'])
                    angles.append([zh, en, found['id'], index])
            if angles:
                row[5] = len(angles) if original[5] else 0
                row[8], row[11] = angles, ''
                row[12:] = [file_info[angles[0][2]]]
                if category in SECTIONED.values():
                    row[2] = sections.get(angles[0][2]) or row[2]
                entries.append(row)
    return result


def reference_bytes(reference):
    if not isinstance(reference, dict):
        raise ValueError('参考图格式错误。')
    if isinstance(reference.get('id'), str):
        path = image_path(reference['id'])
        if path.stat().st_size > LIMIT:
            raise ValueError('参考图过大。')
        return path.read_bytes()
    if isinstance(reference.get('upload'), str):
        return base64.b64decode(reference['upload'], validate=True)
    raise ValueError('参考图格式错误。')


BODY_REFERENCE = '保留原照中可见的肩宽、躯干长短、腰胯轮廓、四肢比例和透视；姿势图用于动作与关节位置，脸和服饰按各自的参考图。'


def source_page(*values):
    for value in values:
        if isinstance(value, str) and value.startswith(('https://', 'http://')) and urlsplit(value).hostname:
            return value
    return ''


def pose_origin(photo, records):
    current = read_sidecar(photo, records)
    own = records.get(current.get('photo_id'), {})
    parent = own.get('parent') or current.get('source_photo_id')
    visited = {current.get('photo_id')}
    while parent in records and parent not in visited:
        visited.add(parent)
        record = records[parent]
        path = ROOT / record['path']
        if any(path.is_relative_to(folder) for folder in (ROOT / ORIGINAL, ROOT / NEGATIVES, ROOT / FINAL / '素材生成原照')):
            try:
                original = image_path(record['path'])
            except (FileNotFoundError, ValueError):
                pass
            else:
                metadata = read_sidecar(original, records)
                return original, source_page(current.get('source'), metadata.get('source'))
        parent = record.get('parent')
    return None, source_page(current.get('source'))


def references_with_pose_origins(images):
    _, records = lineage_records()
    originals = []
    for number, reference in enumerate(images, 1):
        if not isinstance(reference, dict):
            raise ValueError('参考图格式错误。')
        include_original = reference.get('include_original', True)
        if type(include_original) is not bool:
            raise ValueError('附带原照选项无效。')
        origin = None
        page = ''
        if reference.get('category') == '深度姿势':
            raise ValueError('深度姿势已停用，请选择姿势线稿。')
        pose = reference.get('category') in POSE_CATEGORIES
        if isinstance(reference.get('id'), str):
            photo = image_path(reference['id'])
            category = read_sidecar(photo, records).get('category')
            if category == '深度姿势':
                raise ValueError('深度姿势已停用，请选择姿势线稿。')
            pose = pose or category in POSE_CATEGORIES
            if pose:
                origin, page = pose_origin(photo, records)
        yield reference, page, None, pose and include_original and origin is None
        if include_original and origin is not None:
            originals.append(({'id': origin.relative_to(ROOT).as_posix(), 'role': '整图参考', 'category': '身材比例原照',
                               'name': origin.stem, 'zh': BODY_REFERENCE}, page, number, False))
    yield from originals


def composition_bundle(data):
    images = data.get('images')
    mode = data.get('mode')
    size = data.get('size')
    if not isinstance(images, list) or not images:
        raise ValueError('请先选择参考图。')
    if mode not in ('compose', 'tryon', 'face') or size not in ('1024x1536', '1024x1024', '1536x1024'):
        raise ValueError('创作用途或画幅无效。')

    result = io.BytesIO()
    total = 0
    has_face = False
    with ZipFile(result, 'w') as package:
        for number, (reference, _, pose_reference, missing) in enumerate(references_with_pose_origins(images), 1):
            if not isinstance(reference, dict) or len(reference.keys() & {'id', 'upload'}) != 1:
                raise ValueError('每张参考图必须指定一个来源。')
            role = canonical_category(reference.get('role'))
            category = canonical_category(reference.get('category'))
            if role not in CATEGORIES:
                raise ValueError('参考图用途无效。')
            if missing and reference.get('include_original') is True:
                raise ValueError('所选姿势缺少已勾选的配对原照。')
            if pose_reference is not None:
                label = f'配对原照-对应{pose_reference:02d}'
            elif role == '人脸':
                label = '人物辅助' if has_face else '人脸主参考'
                has_face = True
            elif category in POSE_CATEGORIES:
                label = '姿势'
            else:
                label = '整图底图' if mode != 'compose' and role == '整图参考' else role
            parts = [f'{number:02d}', label]
            for field, length in (('name', 70), ('angle', 40)):
                value = reference.get(field, '')
                if not isinstance(value, str):
                    raise ValueError('组合文字格式无效。')
                safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '-', value[:length]).strip(' .')
                if safe and safe not in parts:
                    parts.append(safe)
            source = reference_bytes(reference)
            with Image.open(io.BytesIO(source)) as image:
                suffix = IMPORT_FORMATS.get(image.format)
                if suffix:
                    image.verify()
                else:
                    converted = io.BytesIO()
                    ImageOps.exif_transpose(image).convert('RGB').save(converted, format='PNG')
                    source, suffix = converted.getvalue(), '.png'
            total += len(source)
            if total > LIMIT:
                raise ValueError('组合参考图总计超过 30 MB，请减少参考图或缩小上传图片。')
            package.writestr(f'参考图/{"-".join(parts)}{suffix}', source)
    return result.getvalue()


def mobile_library_bundle(data):
    references = data.get('images')
    if not isinstance(references, list) or not 0 < len(references) <= 1500:
        raise ValueError('请选择 1 至 1500 张本地素材。')
    result = io.BytesIO()
    rows = []
    included = set()
    legacy_ids = defaultdict(list)
    for previous, current in legacy_mood_paths().items():
        if not previous.startswith(f'{LIBRARY}/{MOOD}/'):
            legacy_ids[current].append(previous)
    with ZipFile(result, 'w') as archive:
        def write_photo(path, folder, number):
            with Image.open(path) as photo:
                image = ImageOps.exif_transpose(photo)
                image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
                content = io.BytesIO()
                if folder == 'images' and row['category'] in POSE_CATEGORIES:
                    image.save(content, 'PNG')
                    suffix = 'png'
                else:
                    image.convert('RGB').save(content, 'JPEG', quality=92)
                    suffix = 'jpg'
                name = f'{folder}/{number}.{suffix}'
                archive.writestr(name, content.getvalue())
                if folder == 'images':
                    thumb = image.convert('RGB')
                    thumb.thumbnail((360, 360), Image.Resampling.LANCZOS)
                    preview = io.BytesIO()
                    thumb.save(preview, 'JPEG', quality=83)
                    archive.writestr(row['thumb'], preview.getvalue())
                return name

        for reference, page, original_for, missing in references_with_pose_origins(references):
            identifier = reference.get('id')
            if not isinstance(identifier, str):
                raise ValueError('手机素材包仅支持已保存在工作台的参考图。')
            path = image_path(identifier)
            if original_for is not None:
                row = rows[original_for - 1]
                row['original'] = write_photo(path, 'originals', original_for)
                row['source_path'] = identifier
                continue
            role = canonical_category(reference.get('role'))
            if role not in CATEGORIES or not path.is_relative_to(ROOT / LIBRARY):
                raise ValueError('请从工作台素材库选择需要同步的图片。')
            if path in included:
                raise ValueError('手机素材包中有重复的参考图。')
            included.add(path)
            if missing:
                raise ValueError('所选姿势缺少已勾选的配对原照。')
            number = len(rows) + 1
            row = {field: str(reference.get(field, ''))[:limit] for field, limit in
                   (('category', 24), ('name', 240), ('angle', 240), ('zh', 4000), ('en', 4000))}
            row['category'] = canonical_category(row['category'])
            person_group = reference.get('person_group')
            if role == '人脸' and isinstance(person_group, str) and 0 < len(person_group) <= 512:
                row['person_group'] = hashlib.sha256(person_group.encode('utf-8')).hexdigest()[:32]
            group_id = reference.get('group_id')
            if isinstance(group_id, str) and 0 < len(group_id) <= 512:
                row['group_id'] = hashlib.sha256(group_id.encode('utf-8')).hexdigest()[:32]
            if reference.get('cover') is True:
                row['cover'] = True
            parts = path.relative_to(ROOT).parts
            stable_id = path.relative_to(ROOT).as_posix()
            if parts[1] == MOOD:
                previous = legacy_ids[stable_id]
                if previous:
                    stable_id = previous[0]
                    if len(previous) > 1:
                        row['previous_ids'] = [hashlib.sha256(old.encode('utf-8')).hexdigest()[:32] for old in previous[1:]]
            elif parts[1] == '服饰':
                section, flat = split_section('服饰', parts[2:])
                row['section'] = section or '未分组'
                stable_id = Path(parts[0], '服饰', *flat).as_posix()
            elif len(parts) >= 4 and parts[1] in ASSET_GROUPS:
                previous_folder = parts[2]
                section, flat = split_section(previous_folder, parts[3:])
                if previous_folder in SECTIONED:
                    row['section'] = section or '未分组'
                if previous_folder in POSE_CATEGORIES and legacy_pose_folders().get(flat[0]) == previous_folder:
                    previous_folder = '整图参考'
                stable_id = Path(parts[0], previous_folder, *flat).as_posix()
            row.update(id=hashlib.sha256(stable_id.encode('utf-8')).hexdigest()[:32],
                       role=role, thumb=f'thumbs/{number}.jpg', source_page=page or '')
            row['image'] = write_photo(path, 'images', number)
            rows.append(row)
            if result.tell() > 256 * 1024 * 1024:
                raise ValueError('手机素材包超过 256 MB，请减少选图。')
        if result.tell() > 256 * 1024 * 1024:
            raise ValueError('手机素材包超过 256 MB，请减少选图。')
        index = {'format': 'drawing-mobile-library', 'version': 1,
                 'revision': datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M'),
                 'items': rows}
        index_bytes = json.dumps(index, ensure_ascii=False).encode('utf-8')
        if len(index_bytes) > 8 * 1024 * 1024:
            raise ValueError('素材索引过长，请减少选图。')
        archive.writestr('素材索引.json', index_bytes)
    return result.getvalue()


def generate(data, key):
    prompt = data.get('prompt', '')
    size = data.get('size')
    images = data.get('images', [])
    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 16000:
        raise ValueError('请填写有效的生成提示词。')
    if size not in ('1024x1536', '1024x1024', '1536x1024') or not isinstance(images, list) or not 1 <= len(images) <= 3:
        raise ValueError('请选取一至三张参考图和有效画幅。')
    references = list(references_with_pose_origins(images))
    if any(missing for _, _, _, missing in references):
        raise ValueError('所选姿势缺少配对原照。请导出生图组合 ZIP，并随组合提供用于保持身材比例的原照。')
    if len(references) > 3:
        raise ValueError('加入身材比例原照后超过三张，请导出生图组合 ZIP。')
    for number, (_, _, pose_reference, _) in enumerate(references, 1):
        if pose_reference is not None:
            prompt += f'\n第 {number} 张是第 {pose_reference} 张姿势图的原照。{BODY_REFERENCE}'
    boundary = uuid4().hex
    fields = {'model': 'gpt-image-2', 'prompt': prompt, 'size': size, 'output_format': 'png'}
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode() for name, value in fields.items()]
    for reference, _, _, _ in references:
        source = reference_bytes(reference)
        with Image.open(io.BytesIO(source)) as opened:
            image = ImageOps.exif_transpose(opened).convert('RGB')
            image.thumbnail((2048, 2048))
            buffer = io.BytesIO()
            image.save(buffer, 'JPEG', quality=92)
        parts.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="image[]"; filename="reference.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'.encode(), buffer.getvalue(), b'\r\n'])
    parts.append(f'--{boundary}--\r\n'.encode())
    request = Request('https://api.openai.com/v1/images/edits', b''.join(parts), {
        'Authorization': f'Bearer {key}', 'Content-Type': f'multipart/form-data; boundary={boundary}',
    })
    with build_opener(NoRedirect()).open(request, timeout=180) as response:
        result = json.load(response)
    return base64.b64decode(result['data'][0]['b64_json'], validate=True)


def metadata_path(photo):
    return METADATA / photo.with_name(photo.name + '.json').relative_to(ROOT)


def read_sidecar(photo, records=None):
    sidecar = metadata_path(photo)
    if sidecar.resolve() != sidecar:
        raise ValueError('提示词记录位置无效。')
    details = json.loads(sidecar.read_text(encoding='utf-8')) if sidecar.is_file() else {}
    relative = photo.relative_to(ROOT)
    if relative.parts[0] in (OUTPUT, FINAL, NEGATIVES, TRASH):
        identifier = relative.as_posix()
        if records is None:
            try:
                version = LINEAGE.stat()
            except FileNotFoundError:
                registered = {}
            else:
                registered = lineage_metadata((version.st_ctime_ns, version.st_mtime_ns, version.st_size)).get(identifier, {})
        else:
            registered = next(({**record.get('metadata', {}), 'photo_id': identity}
                               for identity, record in records.items() if record['path'] == identifier), {})
        details = {**details, **registered}
    if 'category' in details:
        details['category'] = canonical_category(details['category'])
    return details


def save_with_rollback(path, data, rollback):
    if path.resolve() != path:
        raise ValueError('记录保存位置无效。')
    path.parent.mkdir(parents=True, exist_ok=True)
    previous = path.read_bytes() if path.is_file() else None
    staged = path.with_name(f'{path.name}.{uuid4().hex}.tmp')
    try:
        staged.write_bytes(data)
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)
    if previous is None:
        rollback.callback(path.unlink, missing_ok=True)
    else:
        rollback.callback(path.write_bytes, previous)


def lineage_records():
    path = LINEAGE
    if path.resolve() != path:
        raise ValueError('照片来历记录位置无效。')
    records = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    return path, records


@lru_cache(maxsize=1)
def lineage_metadata(version):
    _, records = lineage_records()
    return {record['path']: {**record.get('metadata', {}), 'photo_id': identity}
            for identity, record in records.items()}


def write_json(path, value, rollback):
    save_with_rollback(path, json.dumps(value, ensure_ascii=False, indent=2).encode('utf-8'), rollback)


def register_origin(photo, records, rollback):
    metadata = read_sidecar(photo)
    identity = metadata.get('photo_id')
    relative = photo.relative_to(ROOT).as_posix()
    if records.get(identity, {}).get('path') != relative:
        identity = uuid4().hex
        metadata['photo_id'] = identity
        records[identity] = {'path': relative, 'parent': None}
        save_photo_metadata(photo, metadata, records[identity], rollback)
    return metadata


def save_photo_metadata(photo, metadata, record, rollback):
    if photo.relative_to(ROOT).parts[0] in (OUTPUT, FINAL, NEGATIVES):
        record['metadata'] = metadata
    else:
        write_json(metadata_path(photo), metadata, rollback)


def write_indexed_image(file, image, index, marker, entry, metadata=None, *, parent=None, from_parent=None):
    with ARCHIVE_LOCK, ExitStack() as rollback:
        save_indexed_image(file, image, index, marker, entry, metadata, rollback, parent=parent, from_parent=from_parent)
        rollback.pop_all()


def save_indexed_image(file, image, index, marker, entry, metadata, rollback, *, parent=None, from_parent=None):
    if file.resolve() != file or index.resolve() != index:
        raise ValueError('归档位置无效。')
    if file.exists() or metadata_path(file).exists():
        raise ValueError('目标文件夹已有同名文件。')
    if from_parent is not None and not from_parent.is_file():
        raise ValueError('原图已移动，请重新选择。')
    file.parent.mkdir(parents=True, exist_ok=True)
    index_text = index.read_text(encoding='utf-8') if index.exists() else ''
    index_text += '' if marker + '\n' in index_text else f'\n{marker}\n\n'
    index_text = index_text.replace(marker + '\n', f'{marker}\n\n{entry}\n', 1)
    registry, records = lineage_records()
    if from_parent is not None:
        parent = register_origin(from_parent, records, rollback)['photo_id']
    if metadata is not None:
        identity = uuid4().hex
        records[identity] = {'path': file.relative_to(ROOT).as_posix(), 'parent': parent}
        metadata = {**metadata, 'photo_id': identity}
        if parent:
            metadata['source_photo_id'] = parent
        save_photo_metadata(file, metadata, records[identity], rollback)
        write_json(registry, records, rollback)
    save_with_rollback(index, index_text.encode('utf-8'), rollback)
    save_with_rollback(file, image, rollback)


def named_portrait_reference(identifier):
    if not isinstance(identifier, str):
        return ''
    parts = identifier.replace('\\', '/').split('/')
    for category in ('人脸', '退回复核'):
        if category in parts[:-2]:
            return parts[parts.index(category) + 1]
    return ''


def generation_title(name, metadata, category):
    person = metadata.get('person_name') or metadata.get('face_name')
    references = metadata.get('references', [])
    if not person and isinstance(references, list):
        for item in reversed(references):
            if isinstance(item, dict) and item.get('role') == '人脸':
                person = named_portrait_reference(item.get('id')) or item.get('name')
                if person:
                    break
            elif isinstance(item, str) and (person := named_portrait_reference(item)):
                break
    if not person and name:
        return name
    person = re.sub(r'[<>:"/\\|?*\x00-\x1f]', ' ', person or '未指定人物').strip(' .') or '未指定人物'
    if name == person or name.startswith((person + '·', person + '-', person + ' ')):
        return name
    return f'{person}·{name or category}'


def archive(image, source='OpenAI 生成图', metadata=None, folder=OUTPUT, parent=None, *, category='其他', name='', local_source=None):
    with Image.open(io.BytesIO(image)) as result:
        suffix = IMPORT_FORMATS.get(result.format)
        if not suffix:
            raise ValueError('成图支持 PNG、JPEG 和 WebP。')
        result.verify()
    metadata = metadata or {}
    name = generation_title(name, metadata, category)
    for component in (category, name):
        if component and (Path(component).name != component or component in ('.', '..')
                          or Path(component).is_reserved() or re.search(r'[<>:"/\\|?*\x00-\x1f]', component)
                          or component.endswith(('.', ' '))):
            raise ValueError('成图分类或名称不是有效的文件名。')
    index = ROOT / '图片索引.md'
    with ARCHIVE_LOCK, ExitStack() as rollback:
        file = ROOT / folder / category / f'{name}{suffix}'
        number = 2
        while file.exists() or metadata_path(file).exists():
            file = file.with_name(f'{name}-{number}{suffix}')
            number += 1
        relative = file.relative_to(ROOT).as_posix()
        original = None
        if local_source is not None:
            original = Path(local_source).resolve(strict=True)
            image_suffix(original.read_bytes())
            original = save_material_source(original, rollback)
        save_indexed_image(file, image, index, f'## {folder}', f'- [{file.stem}](<{relative}>) · {source}',
                           {**metadata, 'name': file.stem}, rollback, parent=parent, from_parent=original)
        rollback.pop_all()
    return url(relative)


def image_suffix(data, formats=ORIGINAL_FORMATS):
    with Image.open(io.BytesIO(data)) as image:
        suffix = formats.get(image.format)
        if not suffix:
            raise ValueError('暂不支持这类图片格式。')
        image.verify()
        return suffix


def import_image(data):
    image = base64.b64decode(data['upload'], validate=True)
    suffix = image_suffix(image)
    name = Path(data.get('filename', '')).name[:200]
    source = data.get('source', '').strip()
    if len(source) > 2000:
        raise ValueError('来源记录过长。')
    group = data.get('asset_group', '')
    if group and group not in ASSET_GROUPS:
        raise ValueError('原图分类无效。')
    file = ROOT / ORIGINAL / group / f'{datetime.now():%Y-%m-%d_%H%M%S}_{uuid4().hex[:8]}{suffix}'
    relative = file.relative_to(ROOT).as_posix()
    metadata = {'name': name or file.name, 'source': source, 'adult': is_adult_source(source)}
    write_indexed_image(file, image, ROOT / '图片索引.md', '## 原图记录', f'- [{file.stem}](<{relative}>)', metadata)
    return url(relative)


def material_source_folder(source):
    for base in (ROOT / ORIGINAL / LIBRARY, ROOT / LIBRARY):
        if source.is_relative_to(base):
            return Path(*source.relative_to(base).parts[:-1][:2])
    return Path(source.parent.name or '其他来源')


def save_material_source(source, rollback):
    final = ROOT / FINAL
    if source.is_relative_to(final) or source.is_relative_to(ROOT / NEGATIVES):
        return source
    registry, records = lineage_records()
    original_image = source.read_bytes()
    if not any(source.is_relative_to(ROOT / folder) for folder in (ORIGINAL, OUTPUT, LIBRARY)):
        for record in records.values():
            archived = ROOT / record['path']
            if (record.get('metadata', {}).get('original_path') == str(source)
                    and archived.is_relative_to(final) and archived.is_file()
                    and archived.read_bytes() == original_image):
                return archived
        metadata = {'name': source.stem, 'original_path': str(source)}
        source_id = None
    else:
        existing_count = len(records)
        metadata = register_origin(source, records, rollback)
        source_id = metadata['photo_id']
        if len(records) != existing_count:
            write_json(registry, records, rollback)
        for record in records.values():
            archived = ROOT / record['path']
            if (record.get('parent') == source_id and archived.is_relative_to(final / '素材生成原照')
                    and archived.is_file() and archived.read_bytes() == original_image):
                return archived
    file = final / '素材生成原照' / material_source_folder(source) / source.name
    if file.exists() or metadata_path(file).exists():
        file = file.with_stem(f'{file.stem}-{uuid4().hex[:8]}')
    relative = file.relative_to(ROOT).as_posix()
    name = metadata.get('name') or source.stem
    save_indexed_image(file, original_image, ROOT / '图片索引.md', f'## {FINAL}',
                       f'- [{name}](<{relative}>) · 素材生成原照', metadata, rollback, parent=source_id)
    return file


def stage_material(data, *, local_source=None, character='', character_view='', inferred=False):
    kind = canonical_category(data.get('category'))
    if kind not in VIEWS:
        raise ValueError('请选择素材用途。')
    name = data.get('name', '').strip()
    if not name or len(name) > 80:
        raise ValueError('请填写 80 字以内的素材名称。')
    source = Path(local_source).resolve(strict=True) if local_source is not None else active_photo(data.get('id'))
    if local_source is None and not any(source.is_relative_to(ROOT / folder) for folder in (ORIGINAL, OUTPUT, NEGATIVES)):
        raise ValueError('请从底片、待审查原图或工作台成图制作素材。')
    if local_source is not None:
        image_suffix(source.read_bytes())
    image = base64.b64decode(data['upload'], validate=True) if data.get('upload') else source.read_bytes()
    suffix = image_suffix(image)
    pending_folder = PENDING_DIR
    if kind in ('氛围感', '服饰') and data.get('group_by_source') is True and source.is_relative_to(ROOT / NEGATIVES):
        pending_folder = PENDING_DIR / kind / source.parent.relative_to(ROOT / NEGATIVES)
    file = pending_folder / f'{uuid4().hex}{suffix}'
    character = character or data.get('character', '')
    character_view = character_view or data.get('character_view', '')
    if character or character_view:
        if (kind != '人脸' or character_view not in CHARACTER_VIEWS or not isinstance(character, str)
                or not re.fullmatch(r'[\w· -]{1,80}', character) or Path(character).is_reserved()):
            raise ValueError('请填写人物名称并选择人物资产视图。')
        position = CHARACTER_VIEWS.index(character_view) + 1
        file = PENDING_DIR / '人物资产' / character / f'{position}-{character_view}-{uuid4().hex}{suffix}'
    relative = file.relative_to(ROOT).as_posix()
    details = material_details(data)
    with ARCHIVE_LOCK, ExitStack() as rollback:
        archived = save_material_source(source, rollback)
        if kind in POSE_CATEGORIES:
            details['source'] = source_page(details['source'], read_sidecar(archived).get('source'))
        metadata = {'name': name, 'category': kind, **details,
                    'adult': bool(read_sidecar(archived).get('adult') or is_adult_source(details['source']))}
        if character_view:
            metadata.update(character=character, character_view=character_view, angle=character_view,
                            inferred=inferred or data.get('inferred') is True)
        save_indexed_image(file, image, ROOT / '图片索引.md', '## 素材制作记录',
                           f'- [{file.stem}](<{relative}>)', metadata, rollback, from_parent=archived)
        category = material_kind(kind)
        if category in MATERIAL_KINDS:
            recorded_source = source if any(source.is_relative_to(ROOT / folder)
                                            for folder in (ORIGINAL, OUTPUT, NEGATIVES, FINAL, LIBRARY)) else archived
            record_path, entries = review_record_path(recorded_source)
            set_material_mark(entries, recorded_source.name, 'material_done', category, True)
            record_path.parent.mkdir(parents=True, exist_ok=True)
            save_with_rollback(record_path, (json.dumps(entries, ensure_ascii=False, indent=2) + '\n').encode('utf-8'), rollback)
        rollback.pop_all()
    return relative


def material_details(data):
    details = {key: data.get(key, '').strip() for key in ('zh', 'en', 'source')}
    if any(len(details[key]) > limit for key, limit in (('zh', 4000), ('en', 4000), ('source', 2000))):
        raise ValueError('提示词或来源链接过长。')
    if details['source'] and (urlsplit(details['source']).scheme not in ('http', 'https') or not urlsplit(details['source']).hostname):
        raise ValueError('请填写 http 或 https 来源链接。')
    return details


def move_review_record(source, file, rollback, require_clear=False, restore=False):
    old = RECORDS / source.parent.relative_to(ROOT) / RECORD_FILE
    new = RECORDS / file.parent.relative_to(ROOT) / RECORD_FILE
    if old.resolve() != old or new.resolve() != new:
        raise ValueError('审查记录保存位置无效。')
    entries = json.loads(old.read_text(encoding='utf-8')) if old.is_file() else {}
    if source.name not in entries:
        return
    decision = entries[source.name]
    if require_clear and any(decision.get(key) for key in ('delete', 'delete_review', 'rename')):
        raise ValueError('请先处理该照片的删除、复核或改名标记。')
    previous = json.loads(new.read_text(encoding='utf-8')) if new.is_file() else None
    if file.name in (previous or {}):
        raise ValueError('目标已有同名审查记录。')
    if restore:
        decision = {key: value for key, value in decision.items() if key not in ('delete', 'delete_review')}
    if decision:
        save_records(new, {**(previous or {}), file.name: decision})
        if previous is None:
            rollback.callback(new.unlink)
        else:
            rollback.callback(save_records, new, previous)
    save_records(old, {key: value for key, value in entries.items() if key != source.name})
    rollback.callback(save_records, old, entries)


def review_record_path(photo):
    path = RECORDS / photo.parent.relative_to(ROOT) / RECORD_FILE
    if path.resolve() != path:
        raise ValueError('审查记录保存位置无效。')
    entries = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    return path, validate_records(path, entries)


def material_kind(category):
    return canonical_category(category)


def material_folder_kind(parts):
    if len(parts) < 3 or parts[0] not in (LIBRARY, ORIGINAL):
        return ''
    folder = parts[1]
    if parts[0] == LIBRARY and folder == PENDING:
        folder = parts[2] if len(parts) > 3 else ''
    return material_kind(ASSET_GROUPS.get(folder, (folder,))[0])


def set_material_mark(entries, name, field, category, checked):
    record = entries.setdefault(name, {})
    marked = set(record.get(field, ()))
    if checked:
        marked.add(category)
    else:
        marked.discard(category)
    record[field] = [kind for kind in MATERIAL_KINDS if kind in marked]


def generated_materials(visible=None):
    if visible is not None and not visible:
        return {}
    _, records = lineage_records()
    generated = defaultdict(set)
    archived = FINAL + '/素材生成原照/'
    for record in records.values():
        parent = records.get(record.get('parent'))
        if not parent:
            continue
        source = records.get(parent.get('parent')) if parent['path'].startswith(archived) else None
        if visible is not None and parent['path'] not in visible and (not source or source['path'] not in visible):
            continue
        parts = Path(record['path']).parts
        if not parts or parts[0] not in (LIBRARY, TRASH):
            continue
        path = ROOT.joinpath(*parts)
        if not path.is_file():
            continue
        if parts[0] == TRASH:
            try:
                parts = Path(json.loads(trash_manifest(path).read_text(encoding='utf-8'))['original']).parts
            except (OSError, ValueError, KeyError):
                continue
        if len(parts) < 3 or parts[0] != LIBRARY:
            continue
        folder = material_folder_kind(parts)
        try:
            category = material_kind(read_sidecar(path, records).get('category') or folder)
        except (OSError, ValueError, TypeError):
            category = material_kind(folder)
        if category not in MATERIAL_KINDS:
            continue
        generated[parent['path']].add(category)
        if source:
            generated[source['path']].add(category)
    return generated


def active_photo(identifier):
    if not isinstance(identifier, str):
        raise ValueError('请选择照片。')
    try:
        return image_path(identifier, pending=(ROOT / identifier).is_relative_to(PENDING_DIR))
    except FileNotFoundError as error:
        raise ValueError('该照片已移动或无法读取。') from error


def save_photo_review(data):
    with ARCHIVE_LOCK, ExitStack() as rollback:
        photo = active_photo(data.get('id'))
        path, entries = review_record_path(photo)
        existing = entries.get(photo.name, {})
        stars, delete, recheck, rename = (data.get(key, existing.get(key, default))
                                         for key, default in (('stars', 0), ('delete', False),
                                                              ('delete_review', False), ('rename', '')))
        if type(stars) is not int or not 0 <= stars <= 5 or type(delete) is not bool or type(recheck) is not bool or not isinstance(rename, str):
            raise ValueError('审查记录格式无效。')
        if delete and recheck:
            raise ValueError('待删除和待复核请选择一项。')
        if rename and 'rename' in data:
            if rename.lower().endswith(photo.suffix.lower()):
                rename = rename[:-len(photo.suffix)]
            target = rename + photo.suffix
            if (rename in ('', '.', '..') or rename.endswith(('.', ' ')) or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in rename)
                    or Path(target).is_reserved() or len(target.encode('utf-16-le')) > 510):
                raise ValueError('请输入有效的 Windows 文件名。')
            if ((photo.with_name(target).exists() and target.casefold() != photo.name.casefold())
                    or any(other != photo.name and entry.get('rename', '').casefold() == target.casefold()
                           for other, entry in entries.items())):
                raise ValueError('同一文件夹已有这个名称或改名建议。')
            rename = target if target != photo.name else ''
        record = {**existing, 'stars': stars, 'delete': delete, 'delete_review': recheck, 'rename': rename}
        if 'material_kind' in data:
            category = material_kind(data['material_kind'])
            field = data.get('material_field')
            checked = data.get('material_checked')
            if category not in MATERIAL_KINDS or field not in ('material_queue', 'material_done') or type(checked) is not bool:
                raise ValueError('素材标记格式无效。')
            entries[photo.name] = record
            set_material_mark(entries, photo.name, field, category, checked)
        record = {key: value for key, value in record.items() if value}
        if record:
            entries[photo.name] = record
        else:
            entries.pop(photo.name, None)
        if data.get('delete') is True:
            write_json(path, entries, rollback)
            destination = trash_photo(photo, rollback)
            rollback.pop_all()
            remove_empty_photo_folders(photo)
            return {'image': destination.relative_to(ROOT).as_posix(), 'record': record, 'trashed': True}
        save_records(path, entries)
        return {'image': photo.relative_to(ROOT).as_posix(), 'record': record}


def review_photo(photo, kind='', details=None):
    if details is None:
        details = read_sidecar(photo)
    identifier = photo.relative_to(ROOT).as_posix()
    prefix = f'{kind}-' if kind else ''
    return {'id': identifier, 'url': url(identifier, prefix + 'image'), 'thumb': url(identifier, prefix + 'thumb'),
            'adult': details.get('adult') is True, 'name': details.get('name') or photo.name}


def review_page(query):
    roots = (ORIGINAL, NEGATIVES, OUTPUT, FINAL, LIBRARY)
    if query.get('folder_tree') == ['1']:
        folders = set(roots)
        for root in roots:
            for relative in photo_paths(ROOT / root):
                folders.update(parent.as_posix() for parent in (Path(root) / relative).parents if parent.parts)
        return folder_tree_data(folders)
    folders = folder_prefixes(query)
    mode = query.get('status', ['全部图片'])[0]
    if mode not in FILTERS:
        raise ValueError('审查筛选条件无效。')
    terms = query.get('q', [''])[0].casefold().split()
    overall = query.get('overall') == ['1']
    categories = {canonical_category(kind) for kind in query.get('material_kind', ()) if kind}
    if categories.difference(MATERIAL_KINDS, ASSET_GROUPS):
        raise ValueError('素材分类无效。')
    kinds = {material_kind(kind) for category in categories for kind in ASSET_GROUPS.get(category, (category,))}
    progress = mode in ('待生成素材', '已生成素材')
    filter_records = mode not in ('全部图片', '有库外原图', '无匹配原图') or bool(kinds)
    pending_prefix = PENDING_DIR.relative_to(ROOT).as_posix() + '/'
    paths = sorted(f'{folder}/{path}' for folder in roots for path in photo_paths(ROOT / folder))
    if query.get('sources'):
        source = active_photo(query['sources'][0])
        size = source.stat().st_size
        candidates = [path for path in paths if (ROOT / path).stat().st_size == size]
        groups = photo_groups(ROOT, candidates)
        copies = groups.get(source.relative_to(ROOT).as_posix(), ())
        return {'sources': [review_photo(ROOT / path) for path in copies if path.split('/')[0] != LIBRARY]}

    records = load_records(RECORDS) if filter_records else {}
    labels = search_labels(ROOT) if terms else {}
    groups = photo_groups(ROOT, paths) if mode in ('有库外原图', '无匹配原图') else {}

    def decision(path):
        record = records.get(path, {})
        return {key: record[key] for key in ('stars', 'delete') if record.get(key)} if overall else record

    def matches_material(path):
        record = records.get(path, {})
        done = set(record.get('material_done', ())) | generated.get(path, set())
        queued = set(record.get('material_queue', ()))
        marks = queued - done if mode == '待生成素材' else done if mode == '已生成素材' else queued | done
        if not kinds:
            return bool(marks)
        if kinds & marks:
            return True
        if progress:
            return False
        if material_folder_kind(path.split('/')) in kinds:
            return True
        if path.startswith(pending_prefix):
            suggested = read_sidecar(ROOT / path).get('category')
            return ('姿势' if suggested == '整图参考' else suggested) in kinds
        return False

    selected = [path for path in paths
                if (not folders or path.startswith(folders))
                and all(term in f'{path} {labels.get(path, "")} {labels.get("/".join(path.split("/")[:3]) + "/", "")}'.casefold() for term in terms)
                and (mode == '全部图片' or progress
                     or matches(decision(path), mode, any(other.split('/')[0] != LIBRARY for other in groups.get(path, ()))))]
    if mode == '无匹配原图':
        selected = [path for path in selected if path.startswith(LIBRARY + '/')]
    generated = {}
    if progress or kinds:
        generated = generated_materials(set(selected))
        selected = [path for path in selected if matches_material(path)]
    selected = sort_photo_paths(selected, ROOT, query.get('sort', [''])[0])
    limit = 24
    pages = max(1, (len(selected) + limit - 1) // limit)
    page = min(max(1, int(query.get('page', ['1'])[0])), pages)
    visible = selected[(page - 1) * limit:page * limit]
    if overall and not (progress or kinds):
        generated = generated_materials(set(visible))
    items = []
    page_records = {}
    for path in visible:
        photo = ROOT / path
        if not filter_records:
            if photo.parent not in page_records:
                page_records[photo.parent] = review_record_path(photo)[1]
            record = page_records[photo.parent].get(photo.name, {})
        else:
            record = records.get(path, {})
        item = review_photo(photo, 'pending' if photo.is_relative_to(PENDING_DIR) else '')
        items.append({**item, 'record': record, 'material_generated': sorted(generated.get(path, ()))})
    return {'items': items, 'total': len(selected), 'page': page, 'pages': pages}


def update_image_links(paths, rollback):
    # shortcut: matches direct file links; include alias discovery if indexes begin using renamed symlinks.
    names = {path.name.casefold() for path in paths}
    indexes = []
    for folder, directories, files in ROOT.walk():
        if folder == ROOT and DATA.name in directories:
            directories.remove(DATA.name)
        indexes.extend(folder / name for name in files if name.lower().endswith('.md'))
    for index in indexes:
        original = index.read_bytes()
        text = original.decode('utf-8')
        destination = paths.get(index, index)

        def update_link(match):
            link = match[1] or match[2]
            if urlsplit(link).scheme or link.startswith('//'):
                return match[0]
            name, separator, fragment = link.partition('#')
            candidates = [(unquote(link), '')]
            if separator:
                candidates.append((unquote(name), separator + fragment))
            for relative, anchor in candidates:
                if relative and (destination != index or Path(relative).name.casefold() in names):
                    target = (index.parent / relative).resolve()
                    if target in paths or (destination != index and (target.exists() or relative == candidates[-1][0])):
                        updated = Path(os.path.relpath(paths.get(target, target), destination.parent)).as_posix()
                        return '](<' + updated.replace('#', '%23') + anchor + '>)'
            return match[0]

        updated = re.sub(r'\]\((?:<([^>\r\n]+)>|([^)\s]+))\)', update_link, text)
        if updated != text:
            save_with_rollback(index, updated.encode('utf-8'), rollback)


def relocate_photo(source, destination, rollback, restore=False, require_clear=False):
    source_metadata = metadata_path(source)
    destination_metadata = metadata_path(destination)
    if any(path.resolve() != path for path in (source_metadata, destination, destination_metadata)):
        raise ValueError('照片存放位置无效。')
    if destination.exists() or destination_metadata.exists():
        raise ValueError('目标文件夹已有同名文件。')
    central = destination.relative_to(ROOT).parts[0] in (OUTPUT, FINAL, NEGATIVES)
    metadata_target = LINEAGE if central else destination_metadata
    update_image_links({source: destination, source_metadata: metadata_target}, rollback)
    destination.parent.mkdir(parents=True, exist_ok=True)
    move_review_record(source, destination, rollback, restore=restore, require_clear=require_clear)
    if source_metadata.is_file() and not central:
        destination_metadata.parent.mkdir(parents=True, exist_ok=True)
        source_metadata.rename(destination_metadata)
        rollback.callback(destination_metadata.rename, source_metadata)
    source.rename(destination)
    rollback.callback(destination.rename, source)
    if central and source_metadata.is_file():
        record_path, records = lineage_records()
        absorb_metadata(source, destination, source_metadata, records, rollback)
        write_json(record_path, records, rollback)
    else:
        move_lineage(source, destination, rollback)


def absorb_metadata(source, destination, sidecar, records, rollback):
    original = sidecar.read_bytes()
    metadata = json.loads(original)
    if not isinstance(metadata, dict):
        raise ValueError('照片附属记录格式无效。')
    old = source.relative_to(ROOT).as_posix()
    identity = next((key for key, record in records.items() if record['path'] == old), None)
    if identity is None:
        identity = metadata.get('photo_id') or uuid4().hex
        if identity in records:
            identity = uuid4().hex
        records[identity] = {'parent': metadata.get('source_photo_id')}
    records[identity].update(path=destination.relative_to(ROOT).as_posix(),
                             metadata={**records[identity].get('metadata', {}), **metadata, 'photo_id': identity})
    sidecar.unlink()
    rollback.callback(sidecar.write_bytes, original)


def remove_empty_photo_folders(source):
    relative = source.relative_to(ROOT)
    # Keep workflow roots and the material library's category directories.
    root_depth = 2 if relative.parts[0] == LIBRARY else 1
    boundary = ROOT.joinpath(*relative.parts[:root_depth])
    remove_empty_folders(source.parent, boundary)
    remove_empty_folders(metadata_path(source).parent, METADATA)


def remove_empty_folders(start, boundary):
    for folder in (start, *start.parents):
        if folder == boundary or not folder.is_relative_to(boundary):
            break
        try:
            if folder.resolve() != folder or folder.is_symlink() or os.path.isjunction(folder):
                break
            folder.rmdir()
        except OSError:
            break


def move_lineage(source, destination, rollback):
    registry, records = lineage_records()
    relative = source.relative_to(ROOT).as_posix()
    for record in records.values():
        if record['path'] == relative:
            record['path'] = destination.relative_to(ROOT).as_posix()
            write_json(registry, records, rollback)
            break


def photo_lineage(identifier):
    photo = ROOT / identifier
    current = image_path(identifier, pending=photo.is_relative_to(PENDING_DIR), trash=photo.is_relative_to(ROOT / TRASH))
    _, records = lineage_records()
    metadata = read_sidecar(current, records)
    parent_key = metadata.get('photo_id')
    ancestors, descendants = [], []
    ancestor = records.get(parent_key, {}).get('parent') or metadata.get('source_photo_id')
    while ancestor in records and ancestor not in ancestors:
        ancestors.append(ancestor)
        ancestor = records[ancestor].get('parent')
    if parent_key in records:
        parents = {parent_key}
        while parents:
            children = [key for key, item in records.items() if item.get('parent') in parents and key not in descendants]
            descendants.extend(children)
            parents = set(children)

    def related(keys):
        result = []
        for key in keys:
            identifier = records[key]['path']
            photo = ROOT / identifier
            kind = 'pending' if photo.is_relative_to(PENDING_DIR) else 'trash' if photo.is_relative_to(ROOT / TRASH) else ''
            try:
                photo = image_path(identifier, pending=kind == 'pending', trash=kind == 'trash')
            except FileNotFoundError:
                result.append({'id': identifier})
            else:
                result.append(review_photo(photo, kind))
        return result

    source = metadata.get('source', '')
    paired_original = None
    if metadata.get('category') in POSE_CATEGORIES:
        original, page = pose_origin(current, records)
        if original is not None:
            paired_original = review_photo(original)
        source = page or source
    return {'source': source, 'paired_original': paired_original,
            'originals': related(ancestors[::-1]), 'derivatives': related(descendants)}


def photo_list(folder, options):
    prefixes = folder_prefixes(options)
    paths = sorted((path for path in photo_paths(ROOT / folder)
                    if not prefixes or f'{folder}/{path}'.startswith(prefixes)), reverse=True)
    paths = sort_photo_paths(paths, ROOT / folder, options.get('sort', [''])[0])
    if 'page' not in options:
        return [url(f'{folder}/{path}') for path in paths]
    total = len(paths)
    size = 24
    pages = max(1, (total + size - 1) // size)
    page = min(pages, max(1, int(options['page'][0])))
    start = (page - 1) * size
    return {'page': page, 'pages': pages, 'total': total,
            'items': [url(f'{folder}/{path}') for path in paths[start:start + size]]}


def workflow_page(query):
    stage = query.get('stage', [''])[0]
    if stage in WORKFLOW and query.get('folder_tree') == ['1']:
        return directory_tree(WORKFLOW[stage])
    folders = {**{key: ROOT / name for key, name in WORKFLOW.items()}, 'pending': PENDING_DIR, 'trash': ROOT / TRASH}
    if stage not in WORKFLOW:
        return {'counts': {key: sum(1 for _ in workflow_paths(folder)) for key, folder in folders.items()}}
    folder = folders[stage]
    paths = list(workflow_paths(folder))
    result = {}
    if query.get('counts') != ['0']:
        result['counts'] = {key: len(paths) if key == stage else sum(1 for _ in workflow_paths(root))
                            for key, root in folders.items()}
    prefixes = folder_prefixes(query)
    items = sorted((path for path in paths
                    if not prefixes or f'{WORKFLOW[stage]}/{path}'.startswith(prefixes)), reverse=True)
    items = sort_photo_paths(items, folder, query.get('sort', [''])[0])
    reviews = {}
    size = 24
    pages = max(1, (len(items) + size - 1) // size)
    page = min(max(1, int(query.get('page', ['1'])[0])), pages)
    visible = []
    for relative in items[(page - 1) * size:page * size]:
        photo = folder / relative
        metadata = read_sidecar(photo)
        if stage == 'negatives' and photo.suffix.lower() in VIDEO_MIME_TYPES:
            identifier = photo.relative_to(ROOT).as_posix()
            visible.append({'kind': 'video', 'id': identifier, 'name': photo.name,
                            'url': url(identifier, 'video'), 'title': metadata.get('title', ''),
                            'source': metadata.get('source', ''), 'poster': video_poster(photo),
                            **photo_file_info(photo.stat())})
            continue
        item = review_photo(photo, details=metadata)
        record = {}
        if stage == 'draft':
            if photo.parent not in reviews:
                reviews[photo.parent] = review_record_path(photo)[1]
            record = reviews[photo.parent].get(photo.name, {})
        visible.append({**item, 'record': record,
                        'source': metadata.get('source', ''), 'zh': metadata.get('zh', ''), 'en': metadata.get('en', '')})
    return {**result, 'total': len(items), 'page': page, 'pages': pages, 'items': visible}


def video_poster(video):
    stems = (video.stem, '封面') if video.stem == '视频' else (video.stem,)
    for stem in stems:
        for extension in sorted(EXTENSIONS):
            candidate = video.with_name(stem + extension)
            if candidate.is_file() and candidate.resolve() == candidate:
                return url(candidate.relative_to(ROOT).as_posix(), 'thumb')
    return ''


def parse_media(data):
    import workbench_media

    work = workbench_media.resolve(data.get('text'))
    author_folder = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', work['author']).strip(' .')[:48].rstrip(' .') or '未知作者'
    if PureWindowsPath(author_folder).is_reserved():
        author_folder = '_' + author_folder
    platform = work['platform']
    folder = ROOT / NEGATIVES / platform / author_folder / work['post_id']
    token = uuid4().hex
    items = {}
    public_items = []
    has_cover = any(item['id'] == 'cover' for item in work['items'])
    for item in work['items']:
        item_id = item['id']
        is_video = item['kind'] == 'video'
        name = {'video': '视频', 'cover': '封面'}.get(item_id, item_id.replace('photo-', '照片-', 1))
        target = folder / name
        items[item_id] = {**item, 'target': target}
        public = {key: item[key] for key in ('id', 'kind', 'label')}
        if not is_video or has_cover:
            preview_id = 'cover' if is_video else item_id
            public['preview'] = f'/media-preview/{token}/{preview_id}'
        public_items.append(public)
    now = monotonic()
    with MEDIA_SESSION_LOCK:
        while MEDIA_SESSIONS:
            oldest = next(iter(MEDIA_SESSIONS.values()))
            if oldest['expires'] > now and len(MEDIA_SESSIONS) < MEDIA_SESSION_LIMIT:
                break
            MEDIA_SESSIONS.popitem(last=False)
        MEDIA_SESSIONS[token] = {**work, 'items': items, 'expires': now + MEDIA_SESSION_SECONDS}
    return {'token': token, 'title': work['title'], 'author': work['author'],
            'platform': platform, 'folder': folder.relative_to(ROOT).as_posix(), 'items': public_items}


def media_session(token):
    with MEDIA_SESSION_LOCK:
        session = MEDIA_SESSIONS.get(token) if isinstance(token, str) else None
        if session and session['expires'] > monotonic():
            return session
    raise ValueError('解析结果已过期，请重新解析作品链接。')


def media_preview(token, item_id):
    import workbench_media

    item = media_session(token)['items'].get(item_id)
    if not item or item['kind'] != 'photo':
        raise ValueError('找不到这张预览图。')
    with MEDIA_PREVIEW_SLOTS:
        return workbench_media.preview_asset(item)


def save_media_item(work, item):
    import workbench_media

    target = item['target']
    suffixes = (VIDEO_EXTENSION,) if item['kind'] == 'video' else sorted(EXTENSIONS)
    if not target.is_relative_to(ROOT / NEGATIVES) or target.resolve() != target:
        raise ValueError('底片保存位置无效。')
    for suffix in suffixes:
        existing = target.with_suffix(suffix)
        if existing.resolve() != existing:
            raise ValueError('底片保存位置无效。')
        if existing.is_file() and existing.stat().st_size > 0:
            return 'existing', existing.relative_to(ROOT).as_posix()
    library = ROOT / NEGATIVES
    library.mkdir(exist_ok=True)
    with NamedTemporaryFile(dir=library, suffix='.tmp', delete=False) as file:
        staged = Path(file.name)
    try:
        suffix = workbench_media.fetch_asset(item, staged)
        if suffix not in suffixes:
            raise ValueError('暂不支持此文件格式。')
        destination = target.with_suffix(suffix)
        with ARCHIVE_LOCK, ExitStack() as rollback:
            if destination.resolve() != destination:
                raise ValueError('底片保存位置无效。')
            if destination.is_file() and destination.stat().st_size > 0:
                return 'existing', destination.relative_to(ROOT).as_posix()
            destination.parent.mkdir(parents=True, exist_ok=True)
            details = {'source': work['source'], 'title': work['title'], 'author': work['author'],
                       'name': f"{work['title']} · {item['label']}"}
            write_json(metadata_path(destination), details, rollback)
            staged.replace(destination)
            rollback.pop_all()
        return 'saved', destination.relative_to(ROOT).as_posix()
    finally:
        staged.unlink(missing_ok=True)


def download_media(data):
    work = media_session(data.get('token'))
    selected = data.get('items')
    if (not isinstance(selected, list) or not 1 <= len(selected) <= len(work['items'])
            or any(not isinstance(item_id, str) or item_id not in work['items'] for item_id in selected)
            or len(set(selected)) != len(selected)):
        raise ValueError('请选择要下载的视频或照片。')
    results = []
    with MEDIA_DOWNLOAD_LOCK:
        for item_id in selected:
            result = {'id': item_id}
            try:
                result['status'], result['path'] = save_media_item(work, work['items'][item_id])
            except ValueError as error:
                result.update(status='failed', error=str(error))
            except OSError:
                result.update(status='failed', error='无法下载或写入文件，请检查网络和底片目录。')
            results.append(result)
    return {'items': results}


def move_to_trash(data):
    with ARCHIVE_LOCK, ExitStack() as rollback:
        source = active_photo(data.get('id'))
        destination = trash_photo(source, rollback)
        rollback.pop_all()
        remove_empty_photo_folders(source)
    return url(destination.relative_to(ROOT).as_posix(), 'trash-image')


def trash_photo(source, rollback):
    folder = ROOT / TRASH / uuid4().hex
    if folder.resolve() != folder:
        raise ValueError('待清理位置无效。')
    folder.mkdir(parents=True)
    rollback.callback(folder.rmdir)
    destination = folder / source.name
    write_json(trash_manifest(destination), {'original': source.relative_to(ROOT).as_posix()}, rollback)
    relocate_photo(source, destination, rollback)
    return destination


def trash_manifest(photo):
    if photo.parent.parent != ROOT / TRASH or not re.fullmatch(r'[0-9a-f]{32}', photo.parent.name):
        raise ValueError('待清理照片位置无效。')
    manifest = DATA / TRASH / photo.parent.name / '原位置.json'
    if manifest.resolve() != manifest:
        raise ValueError('原位置记录无效。')
    return manifest


def trash_page(query):
    folder = ROOT / TRASH
    paths = list(photo_paths(folder))
    prefixes = folder_prefixes(query)
    tree = query.get('folder_tree') == ['1']
    manifests = {}
    if tree or prefixes:
        for path in paths:
            try:
                manifest = json.loads(trash_manifest(folder / path).read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if isinstance(manifest, dict) and isinstance(manifest.get('original'), str):
                manifests[path] = manifest
        if tree:
            parents = set()
            for manifest in manifests.values():
                original = Path(manifest['original'])
                if (original.drive or not original.parts or original.parts[0] not in (ORIGINAL, NEGATIVES, OUTPUT, FINAL, LIBRARY)
                        or '..' in original.parts):
                    continue
                parents.update(parent.as_posix() for parent in original.parents if parent.parts)
            return folder_tree_data(parents)
        paths = [path for path in paths if path in manifests and manifests[path]['original'].startswith(prefixes)]
    paths.sort(key=lambda path: (folder / path).parent.stat().st_mtime_ns, reverse=True)
    paths = sort_photo_paths(paths, folder, query.get('sort', [''])[0])
    size = 24
    pages = max(1, (len(paths) + size - 1) // size)
    page = min(max(1, int(query.get('page', ['1'])[0])), pages)
    items = []
    for path in paths[(page - 1) * size:page * size]:
        photo = folder / path
        manifest = manifests.get(path) or json.loads(trash_manifest(photo).read_text(encoding='utf-8'))
        item = review_photo(photo, 'trash')
        items.append({**item, 'original': manifest['original'], 'retired': manifest.get('retired') is True})
    return {'items': items, 'total': len(paths), 'page': page, 'pages': pages}


def restore_photo(data):
    if not isinstance(data.get('id'), str):
        raise ValueError('请选择待恢复的照片。')
    with ARCHIVE_LOCK, ExitStack() as rollback:
        try:
            photo = image_path(data['id'], trash=True)
        except FileNotFoundError as error:
            raise ValueError('这张照片已恢复或已从待清理移走。') from error
        manifest = trash_manifest(photo)
        original = manifest.read_bytes()
        details = json.loads(original)
        if details.get('retired'):
            raise ValueError('此素材分类已停用。')
        destination = ROOT / current_material_path(details['original'])
        if (not any(destination.is_relative_to(ROOT / folder) for folder in (LIBRARY, ORIGINAL, OUTPUT, NEGATIVES, FINAL))
                or destination.name != photo.name):
            raise ValueError('原位置无效。')
        relocate_photo(photo, destination, rollback, restore=True)
        manifest.unlink()
        rollback.callback(manifest.write_bytes, original)
        photo.parent.rmdir()
        rollback.pop_all()
        remove_empty_folders(manifest.parent, DATA / TRASH)
        remove_empty_folders(metadata_path(photo).parent, METADATA)
    kind = 'pending-image' if destination.is_relative_to(PENDING_DIR) else 'image'
    return url(destination.relative_to(ROOT).as_posix(), kind)


def move_workflow_photo(data, target, allowed, require_clear=False):
    with ARCHIVE_LOCK, ExitStack() as rollback:
        source = active_photo(data.get('id'))
        relative = source.relative_to(ROOT)
        if relative.parts[0] not in allowed:
            raise ValueError('该图片不在这一步允许处理的目录。')
        parts = relative.parts[1:]
        if len(parts) == 1:
            parts = ('原照' if relative.parts[0] == ORIGINAL else '其他', *parts)
        destination = ROOT / target / Path(*parts)
        relocate_photo(source, destination, rollback, require_clear=require_clear)
        rollback.pop_all()
        remove_empty_photo_folders(source)
    return url(destination.relative_to(ROOT).as_posix())


def archive_workspace_output(data):
    if data.get('batch') is True:
        return move_workflow_photo(data, FINAL, (OUTPUT,), require_clear=True)
    return move_workflow_photo(data, FINAL, (ORIGINAL, OUTPUT))


def approve_pending(data):
    kind = canonical_category(data.get('category'))
    if data.get('confirmed') is not True or kind not in VIEWS:
        raise ValueError('请先查看图片，选择正式分类并确认入库。')
    name = data.get('name', '').strip()
    if not re.fullmatch(r'[\w\u3000-\u303f\U0001F300-\U0001FAFF·・（）() -]{1,80}', name) or Path(name).is_reserved():
        raise ValueError('请填写素材名称，使用文字、数字、空格、连字符或表情符号。')
    details = material_details(data)
    directory = ROOT / LIBRARY / VIEWS[kind]
    with ARCHIVE_LOCK, ExitStack() as rollback:
        try:
            source = image_path(data['id'], pending=True)
        except FileNotFoundError as error:
            raise ValueError('这张照片已不在待分类。') from error
        original_sidecar = metadata_path(source)
        if original_sidecar.resolve() != original_sidecar:
            raise ValueError('提示词记录位置无效。')
        original_metadata = original_sidecar.read_bytes() if original_sidecar.is_file() else None
        metadata = json.loads(original_metadata) if original_metadata is not None else {}
        if kind in SECTIONED:
            directory /= material_section(kind, name, {**metadata, **details})
            directory.mkdir(parents=True, exist_ok=True)
        download = metadata.get('download_url')
        character_view = metadata.get('character_view')
        if character_view:
            character = metadata.get('character')
            if (kind != '人脸' or character_view not in CHARACTER_VIEWS or not isinstance(character, str)
                    or not re.fullmatch(r'[\w· -]{1,80}', character) or Path(character).is_reserved()):
                raise ValueError('人物资产的名称、角度或用途无效。')
            name = character
        elif not download:
            base_name = name
            number = 2
            while os.path.lexists(directory / name):
                suffix = f'-{number}'
                name = base_name[:80 - len(suffix)].rstrip() + suffix
                number += 1
        filename = source.name if download or source.name.startswith('参考-') else f'参考-{source.name}'
        if character_view:
            if any((directory / name).glob(f'{character_view}.*')):
                raise ValueError('此人物已有人物资产视图。请先处理原视图。')
            filename = character_view + source.suffix
        file = directory / name / filename
        sidecar = metadata_path(file)
        index = directory / '索引.md'
        if any(path.resolve() != path for path in (file, sidecar, index)) or file.exists() or sidecar.exists():
            raise ValueError('素材保存位置无效或已有同名文件。')
        move_review_record(source, file, rollback, require_clear=True)
        update_image_links({source: file, original_sidecar: sidecar}, rollback)
        marker = '## 工作台导入\n'
        index_text = index.read_text(encoding='utf-8') if index.is_file() else f'# {Path(VIEWS[kind]).name}\n'
        if marker not in index_text:
            index_text = index_text.rstrip() + f'\n\n{marker}'
        entry = f'- [{name}](<{file.relative_to(directory).as_posix()}>) · {kind}'
        if kind in POSE_CATEGORIES:
            _, records = lineage_records()
            original, page = pose_origin(source, records)
            details['source'] = source_page(details['source'], page)
            if original is not None:
                entry += f' · [素材原照](<{Path(os.path.relpath(original, directory)).as_posix()}>)'
            if details['source']:
                entry += f' · [原图页](<{details["source"]}>)'
        index_text = index_text.replace(marker, f'{marker}\n{entry}\n', 1)
        if not file.parent.is_dir():
            file.parent.mkdir(parents=True)
            rollback.callback(file.parent.rmdir)
        staged = file.with_suffix('.md.tmp')
        rollback.callback(staged.unlink, missing_ok=True)
        staged.write_text(index_text, encoding='utf-8')
        metadata.update({'name': name, 'category': kind, **details})
        metadata['adult'] = bool(metadata.get('adult') or is_adult_source(details['source']))
        write_json(sidecar, metadata, rollback)
        source.rename(file)
        rollback.callback(file.rename, source)
        if original_metadata is not None:
            original_sidecar.unlink()
            rollback.callback(original_sidecar.write_bytes, original_metadata)
        move_lineage(source, file, rollback)
        staged.replace(index)
        rollback.pop_all()
        remove_empty_photo_folders(source)
    return file.relative_to(ROOT).as_posix()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, body, mime, status=200, etag=None):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        if status != 304:
            self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'private, no-cache' if etag else 'no-store')
        if etag:
            self.send_header('ETag', etag)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' blob:; object-src 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def json(self, data, status=200):
        self.send(json.dumps(data, ensure_ascii=False).encode(), 'application/json; charset=utf-8', status)

    def local_host(self):
        return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

    def send_video(self, path):
        with path.open('rb') as file:
            size = os.fstat(file.fileno()).st_size
            first, last = 0, size - 1
            header = self.headers.get('Range')
            if header is not None:
                match = re.fullmatch(r'bytes=(\d{0,20})-(\d{0,20})', header, re.ASCII)
                if match and match[1]:
                    first = int(match[1])
                    if match[2]:
                        last = min(last, int(match[2]))
                elif match and match[2]:
                    first = max(0, size - int(match[2]))
                else:
                    first = size
                if first > last:
                    self.send_response(416)
                    self.send_header('Content-Range', f'bytes */{size}')
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
            remaining = max(0, last - first + 1)
            self.send_response(206 if header is not None else 200)
            self.send_header('Content-Type', VIDEO_MIME_TYPES[path.suffix.lower()])
            self.send_header('Content-Length', str(remaining))
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            if header is not None:
                self.send_header('Content-Range', f'bytes {first}-{last}/{size}')
            self.end_headers()
            try:
                file.seek(first)
                while remaining:
                    chunk = file.read(min(remaining, 256 * 1024))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            except OSError:
                self.close_connection = True

    def do_GET(self):
        if not self.local_host():
            self.send_error(403)
            return
        request = urlsplit(self.path)
        static = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'), '/style.css': ('style.css', 'text/css')}
        try:
            if request.path in static:
                name, mime = static[request.path]
                self.send((WEB / name).read_bytes(), mime + '; charset=utf-8')
            elif request.path == '/api/catalog':
                self.json(catalog())
            elif request.path == '/api/library':
                groups = catalog()
                section_data = {}
                for kind in SECTIONED:
                    base = ROOT / LIBRARY / VIEWS[kind]
                    section_data[kind] = folder_tree_data(
                        (entry.name for entry in base.glob('*')
                         if entry.is_dir() and not entry.is_symlink() and not entry.is_junction()), base)
                self.json({'groups': groups, 'posewear': offline_posewear(groups), 'folder': LIBRARY,
                           'sections': {kind: data['folders'] for kind, data in section_data.items()},
                           'sectionInfo': {kind: data['folderInfo'] for kind, data in section_data.items()}})
            elif request.path in ('/api/history', '/api/final'):
                folder = OUTPUT if request.path == '/api/history' else FINAL
                options = parse_qs(request.query)
                with ARCHIVE_LOCK:
                    if request.path == '/api/final' and options.get('folder_tree') == ['1']:
                        self.json(directory_tree(folder))
                    else:
                        self.json(photo_list(folder, options))
            elif request.path == '/api/pending':
                options = parse_qs(request.query)
                with ARCHIVE_LOCK:
                    if options.get('folder_tree') == ['1']:
                        self.json(directory_tree(PENDING_DIR.relative_to(ROOT).as_posix()))
                    else:
                        self.json(pending_page(int(options.get('page', ['1'])[0]), options.get('category', ()),
                                               options.get('sort', [''])[0],
                                               folder_prefixes(options)))
            elif request.path in ('/api/review', '/api/trash'):
                with ARCHIVE_LOCK:
                    self.json((review_page if request.path == '/api/review' else trash_page)(parse_qs(request.query)))
            elif request.path in ('/api/workflow', '/api/lineage'):
                options = parse_qs(request.query)
                with ARCHIVE_LOCK:
                    self.json(workflow_page(options) if request.path == '/api/workflow' else photo_lineage(options.get('id', [''])[0]))
            elif request.path.startswith('/video/'):
                self.send_video(negative_video_path(unquote(request.path.removeprefix('/video/'))))
            elif request.path.startswith('/media-preview/'):
                _, _, token, item_id = request.path.split('/', 3)
                self.send(media_preview(token, item_id), 'image/jpeg')
            elif request.path.startswith(('/image/', '/thumb/', '/pending-image/', '/pending-thumb/', '/trash-image/', '/trash-thumb/')):
                _, kind, relative = request.path.split('/', 2)
                path = image_path(unquote(relative), pending=kind.startswith('pending-'), trash=kind.startswith('trash-'))
                stat = path.stat()
                version = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
                etag = '"' + '-'.join(f'{part:x}' for part in version) + f'-{kind}"'
                if self.headers.get('If-None-Match') == etag:
                    self.send(b'', 'application/octet-stream', 304, etag=etag)
                elif kind.endswith('thumb'):
                    self.send(thumbnail(path, version), 'image/jpeg', etag=etag)
                else:
                    with Image.open(path) as image:
                        mime = Image.MIME.get(image.format, 'application/octet-stream')
                    self.send(path.read_bytes(), mime, etag=etag)
            else:
                self.send_error(404)
        except (OSError, ValueError):
            self.json({'error': '无法读取该图片或索引。'}, 404)

    def do_POST(self):
        actions = {'/api/import': import_image, '/api/material': stage_material, '/api/approve': approve_pending,
                   '/api/archive': archive_workspace_output,
                   '/api/review': save_photo_review, '/api/trash': move_to_trash, '/api/restore': restore_photo}
        media_actions = {'/api/media/parse': parse_media, '/api/media/download': download_media}
        if self.path not in (*actions, *media_actions, '/api/generate', '/api/composition', '/api/mobile-library') or not self.local_host() or self.headers.get('Origin') != f'http://{self.headers.get("Host")}':
            self.send_error(403)
            return
        key = self.headers.get('Authorization', '')
        if self.path == '/api/generate' and not re.fullmatch(r'Bearer [A-Za-z0-9._-]{10,300}', key):
            self.json({'error': '请输入有效的 OpenAI API Key。'}, 400)
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if self.headers.get_content_type() != 'application/json' or not 0 < length <= LIMIT:
                raise ValueError('请求超过大小限制或格式无效。')
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError('请求格式无效。')
            if self.path in media_actions:
                try:
                    self.json(media_actions[self.path](data))
                except ValueError as error:
                    self.json({'error': str(error)}, 400)
                except OSError:
                    self.json({'error': '暂时无法读取作品，请检查网络后重试。'}, 502)
            elif self.path in actions:
                try:
                    result = actions[self.path](data)
                    self.json(result if self.path == '/api/review' else {'image': result})
                except ValueError as error:
                    self.json({'error': str(error)}, 400)
                except (OSError, KeyError, AttributeError, TypeError, Image.DecompressionBombError):
                    self.json({'error': '无法保存图片，请检查图片格式和存放位置。'}, 400)
            elif self.path in ('/api/composition', '/api/mobile-library'):
                try:
                    export = composition_bundle if self.path == '/api/composition' else mobile_library_bundle
                    self.send(export(data), 'application/zip')
                except (HTTPError, URLError, TimeoutError):
                    self.json({'error': '选中的在线参考图暂时无法读取，请稍后重新导出。'}, 502)
                except ValueError as error:
                    self.json({'error': str(error)}, 400)
                except (OSError, Image.DecompressionBombError):
                    self.json({'error': '组合中有参考图无法读取，请检查源文件。'}, 400)
            else:
                references = [reference.get('id') or reference.get('online') or '会话上传图' for reference in data['images']]
                originals = [active_photo(ref) for ref in references if ref.startswith((ORIGINAL + '/', NEGATIVES + '/'))]
                pose_originals = [image_path(ref['id']) for ref, _, pose, _ in references_with_pose_origins(data['images']) if pose is not None]
                originals = pose_originals or originals
                parent = read_sidecar(originals[0]) if originals else {}
                image = generate(data, key.removeprefix('Bearer '))
                named_references = [{**{key: ref[key] for key in ('role', 'category', 'name') if key in ref}, 'id': identifier}
                                    for ref, identifier in zip(data['images'], references)]
                metadata = {'model': 'gpt-image-2', 'prompt': data['prompt'], 'references': named_references, 'adult': bool(parent.get('adult'))}
                if not any(ref.get('role') == '人脸' or named_portrait_reference(ref['id']) for ref in named_references):
                    metadata['person_name'] = '未指定人物'
                category = {'face': '换脸', 'tryon': '试穿'}.get(data.get('mode'), '组合生图')
                self.json({'image': archive(image, metadata=metadata, category=category, name=data.get('name', ''),
                                            local_source=originals[0] if originals else None)})
        except HTTPError as error:
            messages = {400: '服务拒绝了这次请求，请检查参考图、提示词和模型权限。', 401: 'API Key 无效。', 403: '此 OpenAI 账户无权使用该模型。', 429: 'OpenAI 请求受限，请检查额度或稍后重试。'}
            self.json({'error': messages.get(error.code, f'OpenAI 返回 HTTP {error.code}。')}, 502)
        except (URLError, TimeoutError):
            self.json({'error': '无法连接 OpenAI，或生成等待超时。'}, 502)
        except (ValueError, OSError, KeyError, IndexError, AttributeError, TypeError, Image.DecompressionBombError):
            self.json({'error': '无法处理这次生成。请检查素材格式、文件大小和归档目录。'}, 400)


class WorkbenchServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != 'nt'

    def server_bind(self):
        if os.name == 'nt':
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8788)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--review', action='store_true')
    args = parser.parse_args()
    suffix = '/#review' if args.review else '/'
    try:
        server = WorkbenchServer(('127.0.0.1', args.port), Handler)
    except OSError as error:
        if not args.no_browser and getattr(error, 'winerror', None) in (10013, 10048):
            webbrowser.open(f'http://127.0.0.1:{args.port}{suffix}')
            raise SystemExit(0)
        raise
    with server:
        for folder in (*PHOTO_ROOTS, *VIEWS.values(), PENDING):
            path = ROOT / folder if folder in PHOTO_ROOTS else ROOT / LIBRARY / folder
            path.mkdir(parents=True, exist_ok=True)
        DATA.mkdir(exist_ok=True)
        address = f'http://127.0.0.1:{server.server_port}{suffix}'
        if not args.no_browser:
            Timer(0.3, webbrowser.open, args=(address,)).start()
        server.serve_forever()
