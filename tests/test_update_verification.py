import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch,Mock
from scripts.verify_local_update import PROBE,manifest,ROOT

class UpdateVerificationTests(unittest.TestCase):
    def test_manifest_includes_three_agent_ui_and_backend_migration(self):
        value=manifest(ROOT,True)
        self.assertEqual(value['schema'],'0013_order_history')
        for name in ('frontend/assets/app.js','frontend/assets/agent-operations.mjs','frontend/assets/agent-presentation.mjs','backend/app/operations.py','backend/migrations/versions/0009_manual_operations.py'):
            self.assertIn(name,value['files'])
        self.assertFalse(any(name.startswith('frontend/') for name in manifest(ROOT,False)['files']))

    def probe(self,disk=b'new',served=b'new',schema='0008_agent_operations',route_status=401):
        with tempfile.TemporaryDirectory() as root:
            base=Path(root);(base/'frontend').mkdir();(base/'frontend/index.html').write_bytes(disk)
            expected={'web':True,'schema':'0008_agent_operations','files':{'frontend/index.html':hashlib.sha256(b'new').hexdigest()}}
            opener=Mock()
            def response(url,timeout):
                from urllib.error import HTTPError
                if not isinstance(url,str):
                    self.assertTrue(url.full_url.endswith('/order-progress'))
                    raise HTTPError(url.full_url,route_status,'probe',{},None)
                body=json.dumps({'status':'ready','schema':schema}).encode() if url.endswith('/health') else served
                return io.BytesIO(body)
            opener.open.side_effect=response
            output=io.StringIO()
            with patch('pathlib.Path',return_value=base),patch('urllib.request.build_opener',return_value=opener),patch('sys.stdin',io.StringIO(json.dumps(expected))),contextlib.redirect_stdout(output):
                exec(PROBE,{})
            return json.loads(output.getvalue())

    def test_detects_old_image_old_http_assets_and_missing_migration(self):
        self.assertTrue(self.probe()['ok'])
        self.assertIn('order progress endpoint returned HTTP 404',self.probe(route_status=404)['failures'])
        self.assertIn('frontend/index.html: outdated',self.probe(disk=b'old')['failures'])
        self.assertIn('HTTP /: outdated',self.probe(served=b'old')['failures'])
        self.assertIn('database migration not current',self.probe(schema='0007_agent_collection')['failures'])
