import json
import os
import re
import shutil
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlencode, urlsplit


SITES = {
    'www.bilibili.com': ('B站', 'BiliBili', ('hdslb.com', 'bilibili.com')),
    'www.youtube.com': ('YouTube', 'youtube', ('ytimg.com',)),
    'www.xiaohongshu.com': ('小红书', 'XiaoHongShu', ('xhscdn.com', 'xiaohongshu.com')),
    'www.tiktok.com': ('TikTok', 'TikTok', ('tiktokcdn.com', 'tiktokcdn-us.com', 'byteoversea.com', 'ibytedtos.com')),
    'vimeo.com': ('Vimeo', 'vimeo', ('vimeocdn.com',)),
}
SHORT_HOSTS = {
    'b23.tv': 'www.bilibili.com', 'xhslink.com': 'www.xiaohongshu.com',
    'vm.tiktok.com': 'www.tiktok.com', 'vt.tiktok.com': 'www.tiktok.com',
}
MP4_FORMAT = 'b[ext=mp4]'


def work_url(parts):
    if not parts:
        return ''
    host, path = parts.hostname, parts.path.rstrip('/')
    if host in SHORT_HOSTS:
        return f'https://{host}{path}' if re.fullmatch(r'/(?:a/|m/|o/)?[A-Za-z0-9_-]{3,64}', path) else ''
    query = parse_qs(parts.query)
    if host in ('youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be'):
        video_id = query.get('v', [''])[0] if path == '/watch' and host != 'youtu.be' else ''
        if host == 'youtu.be' or path.startswith(('/shorts/', '/embed/')):
            video_id = path.removeprefix('/shorts/').removeprefix('/embed/').lstrip('/')
        if re.fullmatch(r'[A-Za-z0-9_-]{11}', video_id):
            return 'https://www.youtube.com/watch?v=' + video_id
    if host in ('bilibili.com', 'www.bilibili.com', 'm.bilibili.com') and re.fullmatch(r'/video/(?:BV[0-9A-Za-z]{10}|av[0-9]+)', path):
        page = query.get('p', [''])[0]
        return 'https://www.bilibili.com' + path + (f'?p={page}' if re.fullmatch(r'[1-9][0-9]{0,3}', page) else '')
    if host in ('xiaohongshu.com', 'www.xiaohongshu.com') and re.fullmatch(r'/(?:explore|discovery/item)/[0-9a-f]{24}', path):
        signed = {key: query[key][0] for key in ('xsec_token', 'xsec_source')
                  if key in query and re.fullmatch(r'[A-Za-z0-9_=-]{1,512}', query[key][0])}
        return 'https://www.xiaohongshu.com' + path + ('?' + urlencode(signed) if signed else '')
    if host in ('tiktok.com', 'www.tiktok.com', 'm.tiktok.com') and re.fullmatch(r'/@[A-Za-z0-9_.-]+/video/[0-9]{10,25}', path):
        return 'https://www.tiktok.com' + path
    if host in ('vimeo.com', 'www.vimeo.com', 'player.vimeo.com') and re.fullmatch(r'/(?:video/)?[0-9]{1,15}', path):
        return 'https://vimeo.com/' + path.rsplit('/', 1)[1]
    return ''


def run_ytdlp(url, arguments, timeout, *, format_selector=None):
    if getattr(sys, 'frozen', False):
        command = [str(Path(__file__).resolve().with_name('yt-dlp.exe'))]
    else:
        if find_spec('yt_dlp') is None:
            raise ValueError('请先运行 python -m pip install -U "yt-dlp[default]"，再解析此平台。')
        executable = Path(sys.executable)
        if os.name == 'nt' and executable.name.lower() == 'pythonw.exe':
            executable = executable.with_name('python.exe')
        command = [str(executable), '-m', 'yt_dlp']
    host = urlsplit(url).hostname
    platform, extractor, _ = SITES[host]
    command.extend(['--ignore-config', '--no-plugin-dirs', '--no-cache-dir',
               '--no-playlist', '--no-progress', '--encoding', 'utf-8', '--use-extractors', extractor,
               '--socket-timeout', '12', '--retries', '1', '--extractor-retries', '1'])
    if host == 'www.youtube.com' and shutil.which('node'):
        command.extend(('--js-runtimes', 'node'))
    if format_selector:
        command.extend(('--format', format_selector))
    try:
        completed = subprocess.run([*command, *arguments, '--', url], capture_output=True, timeout=timeout,
                                   encoding='utf-8', errors='replace',
                                   creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    except subprocess.TimeoutExpired as error:
        raise ValueError(f'{platform} 等待超时，请稍后重试。') from error
    if completed.returncode:
        if 'Requested format is not available' in completed.stderr:
            raise ValueError('没有可下载的 MP4 格式。部分平台需要安装 FFmpeg 合并音频和视频。')
        raise ValueError(f'暂时无法读取 {platform} 的作品。请确认作品公开、链接有效，并检查网络或更新 yt-dlp。')
    return completed.stdout


def resolve(url, valid_cover):
    platform, _, _ = SITES[urlsplit(url).hostname]
    try:
        work = json.loads(run_ytdlp(url, ('--dump-single-json', '--skip-download'), 45))
    except json.JSONDecodeError as error:
        raise ValueError(f'未能读取 {platform} 的作品信息。') from error
    if not isinstance(work, dict) or work.get('_type') in ('playlist', 'multi_video') or work.get('is_live'):
        raise ValueError('请提供一条独立作品的链接。')
    identifier = str(work.get('id') or '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', identifier):
        raise ValueError('未能识别作品编号。')
    author = str(work.get('uploader') or work.get('channel') or work.get('uploader_id') or '未知作者').strip()[:100]
    title = str(work.get('title') or '未命名作品').strip()[:260]
    items = [{'id': 'video', 'kind': 'video', 'label': '视频', 'url': url, 'video_source': True}]
    cover = work.get('thumbnail')
    if isinstance(cover, str) and cover.startswith('http://'):
        cover = 'https://' + cover.removeprefix('http://')
    if valid_cover(cover, platform):
        items.append({'id': 'cover', 'kind': 'photo', 'label': '视频封面', 'url': cover, 'platform': platform})
    source = url.split('?', 1)[0] if platform == '小红书' else url
    return {'post_id': identifier, 'source': source, 'platform': platform, 'title': title,
            'author': author, 'items': items}


def download(url, destination, limit):
    selector = MP4_FORMAT
    if shutil.which('ffmpeg'):
        selector = 'bv[ext=mp4]+ba[ext=m4a]/' + MP4_FORMAT
    with TemporaryDirectory(dir=destination.parent) as folder:
        output = Path(folder) / 'video.mp4'
        run_ytdlp(url, ('--no-simulate', '--max-filesize', str(limit), '--merge-output-format', 'mp4',
                        '--format-sort', 'vcodec:h264,acodec:aac', '--paths', folder, '--output', output.name),
                  300, format_selector=selector)
        if not output.is_file():
            raise ValueError('没有下载到 MP4 视频，或视频超过大小限制。')
        if output.stat().st_size > limit:
            raise ValueError('视频超过了下载大小限制。')
        output.replace(destination)
