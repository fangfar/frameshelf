from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen


root = Path(SPECPATH)
helper = Path(workpath) / 'yt-dlp.exe'
digest = '622ed48023cac1daa52a3bf3a6ac38f03514de214b5f0fa069389fd0f6d17e5c'
if not helper.exists() or sha256(helper.read_bytes()).hexdigest() != digest:
    url = 'https://github.com/yt-dlp/yt-dlp/releases/download/2026.11.23/yt-dlp.exe'
    with urlopen(url, timeout=120) as response:
        content = response.read()
    if sha256(content).hexdigest() != digest:
        raise ValueError('yt-dlp.exe SHA-256 mismatch')
    helper.write_bytes(content)

pages = [(str(root / '工作台' / name), '工作台') for name in ('index.html', 'app.js', 'style.css')]
app = Analysis([str(root / '参考工作台.pyw')], datas=[*pages, (str(helper), '.')])
exe = EXE(PYZ(app.pure), app.scripts, app.binaries, app.datas, [],
          name='FrameShelf', console=False, upx=False)
