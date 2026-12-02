import contextlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from scripts import update_local_cached as cached

class CachedUpdateTests(TestCase):
    def test_override_pins_images_and_mounts_only_code_read_only(self):
        images={name:'sha256:'+'a'*64 for name in (*cached.SERVICES,'postgres','redis')}
        config=cached.override_config(images)['services']
        self.assertEqual(set(config),set(images))
        for name,value in config.items():
            self.assertEqual(value['image'],images[name]);self.assertEqual(value['pull_policy'],'never')
            if name in cached.SERVICES:
                self.assertTrue(all(v['read_only'] for v in value['volumes']))
                self.assertEqual({v['target'] for v in value['volumes']},{'/app/backend','/app/frontend','/app/docs/b0/legacy-table-schema.json','/app/data_store.py'})
            else:self.assertNotIn('volumes',value)

    def test_missing_local_image_stops_before_services_or_migrations(self):
        with patch.object(cached,'command',side_effect=subprocess.CalledProcessError(1,['docker'])) as run:
            with self.assertRaisesRegex(RuntimeError,'本地缺少镜像'):cached.cached_images()
        self.assertEqual(run.call_count,1)
        self.assertEqual(run.call_args.args[0][:3],['docker','image','inspect'])

    def run_update(self,fail_check=False):
        calls=[]
        def run(args,**kwargs):
            calls.append(args)
            if fail_check and args[:2]==['docker','run']:raise subprocess.CalledProcessError(1,args)
            return SimpleNamespace(stdout='')
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'backend').mkdir();(root/'backend/requirements.txt').write_text('fastapi==0.115.12\n')
            images={name:'sha256:'+'a'*64 for name in (*cached.SERVICES,'postgres','redis')}
            with patch.object(cached,'ROOT',root),patch.object(cached,'cached_images',return_value=images),patch.object(cached,'command',side_effect=run),contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
                code=cached.main()
            if not fail_check:self.assertTrue((root/'.local/compose.cached.json').exists())
        return code,calls

    def test_dependency_mismatch_cannot_start_migration_or_services(self):
        code,calls=self.run_update(True)
        self.assertEqual(code,1);self.assertEqual(len(calls),1)
        self.assertIn('--network=none',calls[0]);self.assertIn('--pull=never',calls[0])

    def test_migration_precedes_app_start_and_verify_is_last_without_build_or_pull(self):
        code,calls=self.run_update()
        self.assertEqual(code,0)
        compose=[args for args in calls if args[:2]==['docker','compose']]
        self.assertEqual(len(compose),3)
        for args in compose:
            self.assertEqual(args[args.index('--pull')+1],'never')
            self.assertNotIn('--build',args)
            if 'up' in args:self.assertIn('--no-build',args)
            else:self.assertNotIn('--no-build',args)
        self.assertEqual(compose[0][-2:],['postgres','redis'])
        self.assertEqual(compose[1][-1],'migrate');self.assertIn('--no-deps',compose[1])
        self.assertIn('--no-deps',compose[2]);self.assertIn('--force-recreate',compose[2])
        self.assertNotIn('--force-recreate',compose[0])
        self.assertEqual(compose[2][-3:],['web','worker','scheduler'])
        self.assertEqual(calls[-1][-1],'scripts/verify_local_update.py')
