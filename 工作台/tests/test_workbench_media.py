import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import quote
from unittest.mock import Mock, patch

from PIL import Image

import workbench_media as media


POST_ID = '1234567890123456789'
POST_URL = f'https://www.douyin.com/video/{POST_ID}'
PHOTO_URL = 'https://p3.douyinpic.com/photo.png'
VIDEO_URL = 'https://v1.douyinvod.com/video.mp4'


class Response(io.BytesIO):
    status = 200

    def __init__(self, body, url, length=None):
        super().__init__(body)
        self.url = url
        self.headers = {'Content-Length': str(len(body) if length is None else length)}

    def geturl(self):
        return self.url


class WorkbenchMedia(unittest.TestCase):
    def test_resolves_video_and_cover_from_shared_page(self):
        work = {'aweme_id': POST_ID, 'desc': '示例视频', 'author': {'nickname': '示例作者'},
                'video': {'play_addr': {'url_list': ['https://example.com/video.mp4', VIDEO_URL]},
                          'cover': {'url_list': [PHOTO_URL]}}}
        script = json.dumps({'loaderData': {'item_list': [work]}}, ensure_ascii=False)
        share = f'https://www.iesdouyin.com/share/video/{POST_ID}/'
        response = Response(f'<script>window._ROUTER_DATA = {script};</script>'.encode(), share)
        with (patch.object(media, 'open_public', return_value=response) as open_page,
              patch.object(media, 'resolve_browser') as browser):
            result = media.resolve('复制打开抖音 https://v.douyin.com/AbCd12/，看视频')
        self.assertEqual(open_page.call_args.args[0], 'https://v.douyin.com/AbCd12/')
        browser.assert_not_called()
        self.assertEqual((result['source'], result['author'], result['title']), (POST_URL, '示例作者', '示例视频'))
        self.assertEqual([(item['id'], item['url']) for item in result['items']], [('video', VIDEO_URL), ('cover', PHOTO_URL)])

    def test_photo_post_keeps_image_order_and_ignores_recommended_work(self):
        body = [{'aweme_id': '88888888', 'images': [{'url_list': [PHOTO_URL]}]},
                {'aweme_id': POST_ID, 'images': [{'url_list': [PHOTO_URL]}, {'url_list': ['http://x.douyinpic.com/b.png']},
                                                 {'url_list': ['https://p4.byteimg.com/c.png']}]}]
        html = f'<script id="RENDER_DATA">{quote(json.dumps(body))}</script>'
        result = media.parse_work_page(html, ('note', POST_ID))
        self.assertEqual([item['id'] for item in result['items']], ['photo-01', 'photo-03'])
        self.assertEqual(result['source'], POST_URL.replace('/video/', '/note/'))

    def test_browser_fallback_lists_the_public_video_and_its_cover(self):
        page = Mock(url=POST_URL)
        page.content.return_value = '<title>需要浏览器加载的作品</title>'
        page.title.return_value = '浏览器读取的作品 - 抖音'
        page.eval_on_selector.return_value = '标题 - 浏览器读取的作者于20261204发布在抖音'
        page.eval_on_selector_all.side_effect = [
            [{'src': 'https://douyinvod.com.example/video.mp4'}, {'src': VIDEO_URL}],
            [{'source': 'https://other.douyinvod.com/video.mp4', 'poster': 'https://p3.douyinpic.com/other.png'},
             {'source': VIDEO_URL, 'poster': PHOTO_URL}],
        ]
        def empty(url, *_):
            return Response(b'<title>Empty</title>', url)

        with (patch.object(media, 'open_public', side_effect=empty),
              patch.object(media, 'resolve_browser', side_effect=lambda post: media.browser_work(page, post)) as browser):
            result = media.resolve(POST_URL)
        browser.assert_called_once_with(('video', POST_ID))
        self.assertEqual((result['title'], result['author']), ('浏览器读取的作品', '浏览器读取的作者'))
        self.assertEqual([item['url'] for item in result['items']], [VIDEO_URL, PHOTO_URL])

    def test_rejects_other_sites_and_blocks_unapproved_redirects(self):
        for url in ('https://www.douyin.com.evil.example/video/' + POST_ID,
                    'https://www.douyin.com@localhost/video/' + POST_ID,
                    'http://www.douyin.com/video/' + POST_ID,
                    'https://www.douyin.com/user/someone'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                media.work_url(url)
        self.assertFalse(media.asset_url('https://p3.douyinpic.com:443/photo.png', 'photo'))
        self.assertFalse(media.asset_url('https://douyinpic.com.evil.example/photo.png', 'photo'))
        redirect = HTTPError(PHOTO_URL, 302, '', {'Location': 'https://127.0.0.1/photo.png'}, io.BytesIO())
        opener = Mock()
        opener.open.side_effect = redirect
        with patch.object(media, 'build_opener', return_value=opener), self.assertRaisesRegex(ValueError, '不支持'):
            media.preview_asset({'url': PHOTO_URL, 'kind': 'photo'})
        opener.open.assert_called_once()

    def test_actual_image_suffix_and_scaled_photo_preview(self):
        payload = io.BytesIO()
        Image.new('RGB', (960, 480), 'red').save(payload, 'PNG')
        item = {'url': PHOTO_URL.replace('.png', '.jpg'), 'kind': 'photo'}
        with TemporaryDirectory() as directory, patch.object(media, 'open_public', side_effect=[
            Response(payload.getvalue(), item['url']), Response(payload.getvalue(), item['url']),
        ]):
            output = Path(directory) / 'staged.tmp'
            self.assertEqual(media.fetch_asset(item, output), '.png')
            self.assertEqual(output.read_bytes(), payload.getvalue())
            with Image.open(io.BytesIO(media.preview_asset(item))) as image:
                self.assertEqual((image.format, image.size), ('JPEG', (480, 240)))

    def test_malformed_video_and_content_length_do_not_validate(self):
        def box(kind, payload):
            return (8 + len(payload)).to_bytes(4, 'big') + kind + payload

        payload = box(b'ftyp', b'isom\x00\x00\x00\x00') + box(b'moov', b'demo') + box(b'mdat', b'video')
        responses = [Response(payload, VIDEO_URL), Response(payload[:-1], VIDEO_URL),
                     Response(payload[:-1], VIDEO_URL, length=len(payload))]
        with TemporaryDirectory() as directory, patch.object(media, 'open_public', side_effect=responses):
            item = {'url': VIDEO_URL, 'kind': 'video'}
            output = Path(directory) / 'staged.tmp'
            self.assertEqual(media.fetch_asset(item, output), '.mp4')
            with self.assertRaisesRegex(ValueError, '不完整'):
                media.fetch_asset(item, output)
            with self.assertRaisesRegex(ValueError, '不完整'):
                media.fetch_asset(item, output)


if __name__ == '__main__':
    unittest.main()
