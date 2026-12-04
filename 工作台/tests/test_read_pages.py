import json
import runpy
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


class LibraryReads(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        script = Path(__file__).resolve().parents[2] / '参考工作台.pyw'
        self.app = runpy.run_path(str(shutil.copy(script, self.root)))

    def write(self, relative, data=None):
        file = self.root / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b'photo' if data is None else json.dumps(data).encode())
        return file

    def test_catalog_reads_external_changes(self):
        photo = '素材库/氛围感/窗边/一.jpg'
        self.write(photo)
        sidecar = '工作台数据/素材记录/' + photo + '.json'
        review = '工作台数据/审核记录/素材库/氛围感/窗边/记录.json'
        self.write(sidecar, {'zh': '窗光'})
        self.write(review, {'一.jpg': {'stars': 3}})
        image = self.app['catalog']()[0]['images'][0]
        self.assertEqual((image['stars'], image['zh']), (3, '窗光'))
        self.write(sidecar, {'zh': '窗边的散射光'})
        self.write(review, {'一.jpg': {'delete': True}})
        self.assertEqual(self.app['catalog'](), [])
        (self.root / review).unlink()
        self.assertEqual(self.app['catalog']()[0]['images'][0]['zh'], '窗边的散射光')
        (self.root / photo).unlink()
        self.assertEqual(self.app['catalog'](), [])

    def test_workflow_turn_page_only_reads_current_stage(self):
        for i in range(25):
            self.write(f'底片/作品/{i}.jpg')
        self.write('待审查原图/另一组.jpg')
        workflow = self.app['workflow_page']
        query = {'stage': ['negatives'], 'page': ['2']}
        full = workflow(query)
        self.assertEqual(full.pop('counts')['original'], 1)
        scan = Mock(wraps=self.app['workflow_paths'])
        with patch.dict(workflow.__globals__, workflow_paths=scan):
            self.assertEqual(workflow({**query, 'counts': ['0']}), full)
            scan.assert_called_once_with(self.root / '底片')

    def test_archive_and_history_pages_keep_full_list_order(self):
        for folder in ('成图', '工作台成图'):
            for i in range(26):
                self.write(f'{folder}/样例/{i}.jpg')
            self.write(f'{folder}/另外/0.jpg')
            query = {'folder': [f'{folder}/样例'], 'sort': ['name-asc']}
            listing = self.app['photo_list']
            full = listing(folder, query)
            first = listing(folder, {**query, 'page': ['0']})
            last = listing(folder, {**query, 'page': ['999']})
            self.assertEqual((first['page'], last['page'], last['pages'], last['total']), (1, 2, 2, 26))
            self.assertEqual(first['items'] + last['items'], full)
            self.assertEqual(len(first['items']), 24)
            self.assertTrue(last['items'][0].endswith('/24.jpg'))
            self.assertEqual(listing(folder, {'folder': ['空'], 'page': ['2']}),
                             {'items': [], 'page': 1, 'pages': 1, 'total': 0})

    def test_review_progress_and_stars_across_pages(self):
        originals = [f'待审查原图/组/{i:02}.jpg' for i in range(26)]
        for path in originals:
            self.write(path)
        archived = '成图/素材生成原照/原片.jpg'
        material = '素材库/氛围感/窗边/窗.jpg'
        self.write(archived)
        self.write(material)
        self.write('工作台数据/照片来历.json', {
            'source': {'path': originals[-1]},
            'copy': {'path': archived, 'parent': 'source'},
            'child': {'path': material, 'parent': 'copy'},
        })
        record = '工作台数据/审核记录/待审查原图/组/记录.json'
        self.write(record, {'25.jpg': {'stars': 4}})
        query = {'overall': ['1'], 'folder': ['待审查原图/组']}
        page = self.app['review_page']
        self.assertEqual(page(query)['total'], 26)
        last = page({**query, 'page': ['2']})['items'][-1]
        self.assertEqual((last['record'], last['material_generated']), ({'stars': 4}, ['氛围感']))
        self.assertEqual(page({**query, 'status': ['已生成素材']})['items'], [last])
        (self.root / material).unlink()
        self.assertEqual(page({**query, 'page': ['2']})['items'][-1]['material_generated'], [])


if __name__ == '__main__':
    unittest.main()
