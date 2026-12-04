import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from unittest.mock import Mock, patch

from PIL import Image

import workbench_media as media
import video_sources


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
    def test_proxy_rejection_is_reported_after_recognizing_share_text(self):
        short = 'https://v.douyin.com/-AbCdEf123/'
        error = URLError(OSError('Tunnel connection failed: 403 Forbidden'))
        with (patch.object(media, 'open_public', side_effect=error) as request,
              patch.object(media, 'resolve_browser') as browser):
            with self.assertRaisesRegex(ValueError, '已识别抖音链接.*网络代理.*403'):
                media.resolve(f'3.53 Yzg:/ 示例作品！ {short} 复制此链接，打开抖音。')
        self.assertEqual(request.call_args.args[0], short)
        browser.assert_not_called()

    def test_browser_detail_response_supplies_video_without_a_dom_url(self):
        page = Mock(url=POST_URL)
        page.content.return_value = '<title>示例作品</title><video src="blob:placeholder"></video>'
        wrong = {'aweme_detail': {'aweme_id': '88888888', 'video': {'play_addr': {'url_list': [VIDEO_URL]}}}}
        matching = {'aweme_detail': {'aweme_id': POST_ID, 'desc': '示例作品',
                    'video': {'play_addr': {'url_list': [VIDEO_URL]}, 'cover': {'url_list': [PHOTO_URL]}}}}
        result = media.browser_work(page, ('video', POST_ID), (wrong, matching))
        self.assertEqual([item['url'] for item in result['items']], [VIDEO_URL, PHOTO_URL])
        page.eval_on_selector_all.assert_not_called()

    def test_cover_without_media_does_not_end_parse(self):
        data = {'aweme_detail': {'aweme_id': POST_ID, 'video': {'cover': {'url_list': [PHOTO_URL]}}}}
        self.assertIsNone(media.parse_work_page('<title>只有封面</title>', ('video', POST_ID), (data,)))

    def test_normalizes_supported_video_links(self):
        cases = {
            'https://bilibili.com/video/BV1GJ411x7h7?p=2&tracking=1': 'https://www.bilibili.com/video/BV1GJ411x7h7?p=2',
            'https://youtu.be/jNQXAC9IVRw?t=22': 'https://www.youtube.com/watch?v=jNQXAC9IVRw',
            'https://www.youtube.com/shorts/jNQXAC9IVRw': 'https://www.youtube.com/watch?v=jNQXAC9IVRw',
            'https://www.xiaohongshu.com/explore/6411cf99000000001300b6d9': 'https://www.xiaohongshu.com/explore/6411cf99000000001300b6d9',
            'https://www.tiktok.com/@creator/video/6718335390845095173': 'https://www.tiktok.com/@creator/video/6718335390845095173',
            'https://player.vimeo.com/video/76979871': 'https://vimeo.com/76979871',
        }
        for link, canonical in cases.items():
            with self.subTest(link=link):
                self.assertEqual(media.work_url(f'查看 {link}。'), canonical)

    def test_external_extractor_returns_video_and_cover_without_downloading(self):
        url = 'https://www.bilibili.com/video/BV1GJ411x7h7'
        cover = 'https://i0.hdslb.com/bfs/example.jpg'
        payload = json.dumps({'id': 'BV1GJ411x7h7', 'uploader': '测试作者', 'title': '测试视频',
                              'thumbnail': cover.replace('https:', 'http:')})

        def short_response(short, allowed, *_):
            self.assertTrue(allowed(url))
            self.assertFalse(allowed('https://vimeo.com/76979871'))
            self.assertFalse(allowed('http://127.0.0.1/video/BV1GJ411x7h7'))
            return Response(b'', url)

        with (patch.object(video_sources, 'run_ytdlp', return_value=payload) as extract,
              patch.object(media, 'open_public', side_effect=short_response)):
            work = media.resolve('在这里打开 https://b23.tv/example')
        extract.assert_called_once_with(url, ('--dump-single-json', '--skip-download'), 45)
        self.assertEqual((work['platform'], work['source']), ('B站', url))
        self.assertEqual([(item['id'], item['url']) for item in work['items']], [('video', url), ('cover', cover)])
        self.assertFalse(media.external_cover('https://i0.hdslb.com.example.org/img.jpg', 'B站'))

    def test_external_download_is_validated_before_publish(self):
        link = 'https://vimeo.com/76979871'
        item = {'url': link, 'kind': 'video', 'video_source': True}

        def fake_download(url, args, timeout, **kwargs):
            self.assertEqual(url, link)
            folder = Path(args[args.index('--paths') + 1])
            (folder / args[args.index('--output') + 1]).write_bytes(b'not a video')

        with TemporaryDirectory() as directory, patch.object(video_sources, 'run_ytdlp', side_effect=fake_download):
            output = Path(directory) / 'staged.tmp'
            with self.assertRaisesRegex(ValueError, '不完整'):
                media.fetch_asset(item, output)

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

    def test_short_link_with_html_jump_resolves_slides(self):
        short = 'https://v.douyin.com/AbCd12/'
        slides = f'https://www.iesdouyin.com/share/slides/{POST_ID}/'
        note = f'https://www.iesdouyin.com/share/note/{POST_ID}/'
        item = {'aweme_id': POST_ID, 'images': [{'url_list': [PHOTO_URL]}]}
        body = f'<script>window._ROUTER_DATA = {json.dumps({"item_list": [item]})};</script>'

        def public_page(url, allowed, *_args, **kwargs):
            self.assertTrue(allowed(url))
            self.assertEqual(kwargs['user_agent'], media.SHARE_USER_AGENT)
            if url == short:
                return Response(f'<a href="https://example.com/video/{POST_ID}">unrelated</a><a href="{slides}">Continue</a>'.encode(), url)
            return Response(body.encode() if url == slides else b'<title>Empty</title>', url)

        with (patch.object(media, 'open_public', side_effect=public_page) as pages,
              patch.object(media, 'resolve_browser') as browser):
            result = media.resolve(short)
        self.assertEqual(result['source'], f'https://www.douyin.com/note/{POST_ID}')
        self.assertEqual([item['url'] for item in result['items']], [PHOTO_URL])
        self.assertEqual([call.args[0] for call in pages.call_args_list], [short, note, slides])
        browser.assert_not_called()

    def test_recognizes_mobile_slides_and_desktop_modal_links(self):
        self.assertEqual(media.work_url(f'https://www.iesdouyin.com/share/slides/{POST_ID}/'),
                         f'https://www.douyin.com/note/{POST_ID}')
        self.assertEqual(media.work_url(f'https://www.douyin.com/user/example?modal_id={POST_ID}'), POST_URL)
        with self.assertRaisesRegex(ValueError, '作品本身'):
            media.work_url('https://www.hellotik.app/zh/douyin')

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
        def empty(url, *_, **kwargs):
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
