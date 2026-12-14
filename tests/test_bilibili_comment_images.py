import json
import os
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, MagicMock

from PIL import Image
from tools.bilibili_raw import comment_images as arch


class CommentImagesTests(unittest.TestCase):
    def test_public_only_and_cache(self):
        with TemporaryDirectory() as tmp:
            d=Path(tmp)
            # User-info in the URL and non-CDN hosts must not reach the network.
            with patch.object(arch.requests,'Session') as session:
                for url in ('https://other.example/a.jpg','https://u:p@i0.hdslb.com/a.jpg'):
                    self.assertEqual(arch.fetch(url,d)['status'],'failed')
                session.assert_not_called()
            b=BytesIO();Image.new('RGB',(16,9),'green').save(b,format='PNG')
            client=MagicMock()
            client.get.return_value.status_code=200
            client.get.return_value.content=b.getvalue()
            with patch.object(arch.requests,'Session') as session:
                session.return_value.__enter__.return_value=client
                url='http://i0.hdslb.com/bfs/new_dyn/abcd.png'
                first=arch.fetch(url,d)
                self.assertEqual(first['sha256'],arch.digest(b.getvalue()))
                self.assertEqual(arch.fetch(url,d),first)
                client.get.assert_called_once()
                self.assertFalse(client.trust_env)
                args,kwargs=client.get.call_args
                self.assertTrue(args[0].startswith('https://'))
                self.assertNotIn('Cookie',kwargs['headers'])
                self.assertFalse(kwargs['allow_redirects'])

    def test_ranking_context_references_and_ocr_status(self):
        with TemporaryDirectory() as tmp:
            d=Path(tmp);batch=d/'batch';dest=d/'images'
            pic='https://i0.hdslb.com/bfs/new_dyn/a.jpg'
            root=dict(rpid='123',nickname='root',text='root message',url='https://example/r',pictures=[dict(img_src=pic)])
            row=dict(rpid='234',nickname='child',text='child message',url='https://example/c',pictures=[dict(img_src=pic)],
                     bvid='BV1',observed_at='when',source='raw',source_pointer='/replies/1',position=1,root=root,parent=root)
            files=[]
            for name in arch.RANKS:
                path=batch/name
                arch.put(path,(json.dumps(row)+'\n').encode())
                files.append(arch.ref(path))
            arch.put(batch/'manifest.json',dict(files=files))
            refs,snap=arch.ranks(batch,dest)
            self.assertEqual(len(refs[pic]),9)
            self.assertEqual({v['role'] for v in refs[pic]},{'root','parent','ranked'})
            self.assertEqual({v['rpid'] for v in refs[pic] if v['role']=='parent'},{'123'})
            # Unavailable attachment still retains its URL, reason and references.
            arch.publish([dict(status='failed',sha256=None,source_url=pic,error='HTTP 403')],refs,snap,dest)
            arch.render(dest)
            verified=arch.verify(dest)
            self.assertEqual(verified['failed_urls'],{pic:'HTTP 403'})
            self.assertEqual(verified['reference_role_counts'],dict(root=3,parent=3,ranked=3))
