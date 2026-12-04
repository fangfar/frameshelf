import io
import json
import runpy
import shutil
import tempfile
import unittest
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from PIL import Image


VIDEO = b'\x00\x00\x00\x18ftypmp42video for range tests'
FOLDER = '底片/作品/第一组'


class MediaWorkbench(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        script = Path(__file__).resolve().parents[2] / '参考工作台.pyw'
        app = runpy.run_path(str(shutil.copy(script, self.root)))
        server = app['WorkbenchServer'](('127.0.0.1', 0), app['Handler'])
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.base = f'http://127.0.0.1:{server.server_port}'

    def write(self, relative, data):
        file = self.root / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
        return file

    def request(self, path, payload=None, headers=None):
        headers = dict(headers or {})
        body = None
        if payload is not None:
            headers.update({'Origin': self.base, 'Content-Type': 'application/json'})
            body = json.dumps(payload).encode()
        return urlopen(Request(self.base + path, body, headers), timeout=5)

    def read_json(self, path):
        with self.request(path) as response:
            return json.load(response)

    def test_local_video_and_photo_share_workflow(self):
        video = f'{FOLDER}/视频.mp4'
        cover = f'{FOLDER}/封面.png'
        source = 'https://www.douyin.com/video/123456789'
        self.write(video, VIDEO)
        details = {'title': '测试作品', 'source': source}
        self.write(f'工作台数据/素材记录/{video}.json', json.dumps(details).encode())
        image_path = self.root / cover
        Image.new('RGB', (16, 12), 'blue').save(image_path)
        self.write('底片/其他作品/短片.webm', b'other video')
        self.write('待审查原图/短片.mp4', VIDEO)

        query = urlencode({'stage': 'negatives', 'folder': FOLDER})
        workflow = self.read_json('/api/workflow?' + query)
        self.assertEqual((workflow['total'], workflow['counts']['negatives'], workflow['counts']['original']), (2, 3, 0))
        items = {item['id']: item for item in workflow['items']}
        video_item = items[video]
        self.assertEqual((video_item['kind'], video_item['title'], video_item['source']), ('video', '测试作品', source))
        self.assertEqual(video_item['poster'], items[cover]['thumb'])
        with self.request(video_item['poster']) as response:
            self.assertEqual(response.headers.get_content_type(), 'image/jpeg')
            with Image.open(io.BytesIO(response.read())) as image:
                self.assertEqual(image.size, (16, 12))
        with self.request(items[cover]['url']) as response:
            self.assertEqual(response.headers.get_content_type(), 'image/png')
            self.assertEqual(response.read(), image_path.read_bytes())

    def test_local_video_full_read_and_byte_range(self):
        video = '底片/作品/短片.mp4'
        self.write(video, VIDEO)
        path = '/video/' + quote(video)
        with self.request(path) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers.get_content_type(), 'video/mp4')
            self.assertEqual(response.headers['Accept-Ranges'], 'bytes')
            self.assertEqual(response.read(), VIDEO)
        with self.request(path, headers={'Range': 'bytes=4-7'}) as response:
            self.assertEqual(response.status, 206)
            self.assertEqual(response.headers['Content-Range'], f'bytes 4-7/{len(VIDEO)}')
            self.assertEqual(response.read(), b'ftyp')
        with self.assertRaises(HTTPError) as invalid_range:
            self.request(path, headers={'Range': 'bytes=1000-'})
        with invalid_range.exception as response:
            self.assertEqual(response.code, 416)
            self.assertEqual(response.headers['Content-Range'], f'bytes */{len(VIDEO)}')
        self.write('待审查原图/短片.mp4', VIDEO)
        with self.assertRaises(HTTPError) as outside_library:
            self.request('/video/' + quote('待审查原图/短片.mp4'))
        with outside_library.exception as response:
            self.assertEqual(response.code, 404)

    def test_removed_online_media_endpoints_are_unavailable(self):
        for path, payload in (('/api/media/parse', {'text': '作品分享链接'}),
                              ('/api/media/download', {'token': 'demo', 'items': ['video']}),
                              ('/media-preview/demo/cover', None)):
            with self.subTest(path=path):
                with self.assertRaises(HTTPError) as unavailable:
                    self.request(path, payload)
                with unavailable.exception as response:
                    self.assertIn(response.code, (403, 404))


if __name__ == '__main__':
    unittest.main()
