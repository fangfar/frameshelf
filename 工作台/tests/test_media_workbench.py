import json
import runpy
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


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
        self.video = b'\x00\x00\x00\x18ftypmp42video for range tests'
        self.fail_cover = True
        self.resolver = SimpleNamespace(resolve=Mock(return_value={
            'post_id': '123456789', 'source': 'https://www.douyin.com/video/123456789', 'platform': '抖音',
            'title': '测试作品', 'author': '作者/别名', 'items': [
                {'id': 'video', 'kind': 'video', 'label': '视频', 'url': 'https://video.example/'},
                {'id': 'cover', 'kind': 'photo', 'label': '封面', 'url': 'https://cover.example/'},
                {'id': 'photo-01', 'kind': 'photo', 'label': '照片 1', 'url': 'https://photo.example/'},
            ],
        }), fetch_asset=Mock(side_effect=self.fetch), preview_asset=Mock(return_value=b'preview'))
        modules = patch.dict(sys.modules, workbench_media=self.resolver)
        modules.start()
        self.addCleanup(modules.stop)

    def request(self, path, payload=None, headers=None):
        headers = dict(headers or {})
        body = None
        if payload is not None:
            headers.update({'Origin': self.base, 'Content-Type': 'application/json'})
            body = json.dumps(payload).encode()
        return urlopen(Request(self.base + path, body, headers), timeout=5)

    def read_json(self, path, payload=None):
        with self.request(path, payload) as response:
            return json.load(response)

    def fetch(self, item, staged):
        if item['kind'] == 'video':
            staged.write_bytes(self.video)
            return '.mp4'
        if item['id'] == 'cover' and self.fail_cover:
            staged.write_bytes(b'partial download')
            raise ValueError('下载中断')
        staged.write_bytes(b'photo')
        return '.webp'

    def test_download_only_selected_media_and_retry(self):
        parsed = self.read_json('/api/media/parse', {'text': '作品分享链接'})
        self.assertEqual(parsed['folder'], '底片/抖音/作者_别名/123456789')
        self.assertFalse((self.root / '底片').exists())
        self.assertEqual({item['id'] for item in parsed['items']}, {'video', 'cover', 'photo-01'})
        self.assertTrue(all('url' not in item for item in parsed['items']))
        with self.request(parsed['items'][1]['preview']) as response:
            self.assertEqual(response.headers.get_content_type(), 'image/jpeg')
            self.assertEqual(response.read(), b'preview')

        payload = {'token': parsed['token'], 'items': ['video', 'cover']}
        video, cover = self.read_json('/api/media/download', payload)['items']
        self.assertEqual((video['status'], cover['status']), ('saved', 'failed'))
        self.assertEqual(video['path'], f"{parsed['folder']}/视频.mp4")
        self.assertEqual([path.name for path in (self.root / '底片').rglob('*') if path.is_file()], ['视频.mp4'])
        self.fail_cover = False
        video, cover = self.read_json('/api/media/download', payload)['items']
        self.assertEqual((video['status'], cover['status']), ('existing', 'saved'))
        self.assertEqual(cover['path'], f"{parsed['folder']}/封面.webp")
        self.assertEqual([call.args[0]['id'] for call in self.resolver.fetch_asset.call_args_list],
                         ['video', 'cover', 'cover'])

        query = urlencode({'stage': 'negatives', 'folder': parsed['folder']})
        workflow = self.read_json('/api/workflow?' + query)
        self.assertEqual(workflow['counts']['negatives'], 2)
        items = {item['id']: item for item in workflow['items']}
        self.assertTrue(items[cover['path']]['thumb'].startswith('/thumb/'))
        video_item = items[video['path']]
        self.assertEqual((video_item['kind'], video_item['title']), ('video', '测试作品'))
        self.assertEqual(video_item['poster'], items[cover['path']]['thumb'])
        with self.request(video_item['url'], headers={'Range': 'bytes=4-7'}) as response:
            self.assertEqual(response.status, 206)
            self.assertEqual(response.headers['Content-Range'], f'bytes 4-7/{len(self.video)}')
            self.assertEqual(response.read(), b'ftyp')
        with self.assertRaises(HTTPError) as invalid_range:
            self.request(video_item['url'], headers={'Range': 'bytes=1000-'})
        self.assertEqual(invalid_range.exception.code, 416)
        invalid_range.exception.close()

    def test_unknown_item_cannot_download(self):
        parsed = self.read_json('/api/media/parse', {'text': '作品分享链接'})
        payload = {'token': parsed['token'], 'items': ['https://example.com/video.mp4']}
        with self.assertRaises(HTTPError) as invalid_item:
            self.request('/api/media/download', payload)
        self.assertEqual(invalid_item.exception.code, 400)
        invalid_item.exception.close()
        self.resolver.fetch_asset.assert_not_called()
        self.assertFalse((self.root / '底片').exists())


if __name__ == '__main__':
    unittest.main()
