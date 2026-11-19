from copy import deepcopy
from datetime import timedelta
import tempfile
from pathlib import Path
from unittest import TestCase
from uuid import uuid4
from openpyxl import load_workbook
from backend.app.datasets import dataset_directory
from backend.app.collection_export import write_workbook
from backend.app.agent_policy import traffic_report
from test_halfhour import sample
from scripts.check_store_isolation import PROBE


class StoreIsolationTests(TestCase):
    def test_two_stores_same_timestamp_and_sku_keep_separate_data_and_updates(self):
        end,pet=sample();convenience=deepcopy(pet)
        for r in convenience:
            r['command_id']=str(uuid4())
            if r['dataset']=='traffic':r['snapshot']['metrics']['poi_view_uv']+=1000
        def product(name):
            return {'command_id':str(uuid4()),'dataset':'products','collected_at':end,
                    'snapshot':{'dataset':'products','collected_at':end.isoformat(),
                    'metrics':{'products':[{'sku_id':'same-sku','name':name,'month_sale':10,'stock':20}]}}}
        pet.append(product('宠物用品'));convenience.append(product('便利店商品'))
        with tempfile.TemporaryDirectory() as root:
            workspace=uuid4();paths=[dataset_directory(root,workspace,uuid4())/'meituan_data.xlsx' for _ in range(2)]
            for path,records in zip(paths,(pet,convenience)):
                path.parent.mkdir(parents=True)
                write_workbook(path,records,'Asia/Shanghai',[traffic_report(records,end,'Asia/Shanghai')['table']])
            self.assertNotEqual(paths[0],paths[1]);original=paths[1].read_bytes()
            def read(path):
                book=load_workbook(path,read_only=True)
                try:
                    products=list(book['商品数据'].values)
                    table=list(book['半小时分析数据'].values)
                    return products[1][3],dict(zip(table[0],table[1]))['poi_view_uv']
                finally:book.close()
            self.assertEqual(read(paths[0]),('宠物用品',576))
            self.assertEqual(read(paths[1]),('便利店商品',1576))
            for r in pet:
                if r['dataset']=='traffic' and r['collected_at']==end:r['snapshot']['metrics']['poi_view_uv']=600
            write_workbook(paths[0],pet,'Asia/Shanghai',[traffic_report(pet,end,'Asia/Shanghai')['table']])
            self.assertEqual(read(paths[0]),('宠物用品',600))
            self.assertEqual(paths[1].read_bytes(),original)

    def test_diagnostic_probe_compiles_and_is_read_only(self):
        compile(PROBE,'store-isolation-probe','exec')
        self.assertIn('SET TRANSACTION READ ONLY',PROBE)
        self.assertNotIn('secret_cipher',PROBE)
