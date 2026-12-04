"""手机素材下载页：把导出目录里的 APK 和素材包在局域网内提供给手机下载。"""

import html
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

FOLDER = Path(__file__).resolve().parents[1] / '导出'
PORT = 8789
EXTENSIONS = {'.apk', '.zip'}


def downloadable(path):
    return path.suffix.lower() in EXTENSIONS and not path.is_symlink() and path.is_file()


def files():
    items = [path for path in FOLDER.iterdir() if downloadable(path)]
    return sorted(items, key=lambda p: (p.suffix.lower() != '.apk', p.name))


def page():
    rows = []
    for path in files():
        size = path.stat().st_size
        label = f'{size / 1024 / 1024:.1f} MB' if size > 1024 * 1024 else f'{size / 1024:.0f} KB'
        hint = ''
        if path.suffix.lower() == '.apk':
            hint = '<span class="hint">先装这个</span>'
        elif path.name.endswith('.zip'):
            hint = '<span class="hint">素材包，按编号顺序导入</span>'
        rows.append(
            f'<a class="row" href="/{quote(path.name)}"><span class="name">{html.escape(path.name)}'
            f'{hint}</span><span class="size">{label}</span></a>')
    body = '\n'.join(rows) or '<p>目录里还没有可下载的文件。</p>'
    return f'''<!doctype html>
<html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>绘图素材下载</title>
<style>
body{{margin:0;padding:24px 18px 48px;font:16px/1.6 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:#f6f5f2;color:#222}}
h1{{font-size:19px;margin:0 0 4px}}
p.note{{margin:0 0 22px;color:#666;font-size:14px}}
.row{{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:14px 16px;margin-bottom:10px;background:#fff;border-radius:12px;text-decoration:none;color:#222;box-shadow:0 1px 2px rgba(0,0,0,.06)}}
.name{{font-weight:600;word-break:break-all}}
.hint{{display:block;font-weight:400;font-size:13px;color:#8a8a8a;margin-top:2px}}
.size{{color:#888;font-size:13px;white-space:nowrap}}
</style>
<h1>绘图素材下载</h1>
<p class="note">手机和电脑连同一个 Wi-Fi，逐个点开下载。素材包导入「绘图组合」后按编号顺序一个一个来。</p>
{body}
</html>'''


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FOLDER), **kwargs)

    def guess_type(self, path):
        if path.lower().endswith('.apk'):
            return 'application/vnd.android.package-archive'
        if path.lower().endswith('.zip'):
            return 'application/zip'
        return super().guess_type(path)

    def do_GET(self):
        if self.path in ('/', '/index.html'):
            body = page().encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def send_head(self):
        name = unquote(urlsplit(self.path).path.removeprefix('/'))
        if not name or '/' in name or chr(92) in name or ':' in name or not downloadable(FOLDER / name):
            self.send_error(404)
            return None
        return super().send_head()

    def log_message(self, *args):
        pass


if __name__ == '__main__':
    FOLDER.mkdir(exist_ok=True)
    print(f'下载目录：{FOLDER}')
    print(f'本机：http://127.0.0.1:{PORT}/')
    server = ThreadingHTTPServer(('0.0.0.0', PORT), Handler)
    server.serve_forever()
