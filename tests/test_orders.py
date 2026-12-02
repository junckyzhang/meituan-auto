import copy
from datetime import datetime,timezone,timedelta
from io import BytesIO
import unittest
from backend.app.orders import validate_orders,ORDER_HEADERS,ITEM_HEADERS,order_workbook
from backend.app.collection import validate_snapshot,validate_identity_evidence
from backend.app.domain import DomainError


def order(day='2026-11-26',sequence='3',order_id='3802405400968131000'):
    f=dict.fromkeys(ORDER_HEADERS)
    f.update({'日期':day,'订单序号':sequence,'订单号':order_id,'下单时间':day+' 10:06:00',
              '顾客姓名':'测试顾客','顾客标签':'门店新客','商家预计收入':22.55,'运费实付':7.11,'商家预计收入（扣除运费）':999})
    p=dict.fromkeys(ITEM_HEADERS);p.update({'商品名称':'测试商品','数量':1,'活动价':25,'货号':'000123','UPC':'000456'})
    return {'fields':f,'items':[p,dict(p,商品名称='第二商品')]}


def snapshot():
    return {'dataset':'orders','observed_store_id':'store-a','collected_at':datetime.now(timezone.utc).isoformat(),'parts':['orders'],
            'metrics':{'target_date':'2026-11-26','days':[
                {'date':'2026-11-26','orders':[order()],'cancelled_sequences':['3'],'all_complete':True,'cancelled_complete':True}],
                'errors':[]}}


class OrderCollectionTests(unittest.TestCase):
    def test_optional_order_and_item_fields_accept_null_for_valid_orders(self):
        v=snapshot();day=v['metrics']['days'][0];day['cancelled_sequences']=[]
        f=day['orders'][0]['fields'];f.update(订单号=None,下单时间=None,商家预计收入=None,运费实付=None)
        day['orders'][0]['items']=[dict.fromkeys(ITEM_HEADERS)]
        cleaned=validate_orders(v)['metrics']['days'][0]['orders'][0]
        self.assertIsNone(cleaned['fields']['商家预计收入（扣除运费）'])
        self.assertIsNone(cleaned['items'][0]['数量'])
        day['orders'][0]['items']=[]
        cleaned=validate_orders(v)['metrics']['days'][0]['orders'][0]
        from openpyxl import load_workbook
        book=load_workbook(BytesIO(order_workbook([dict(cleaned,validity='有效订单')])))
        self.assertEqual(book.active.max_row,2)
        self.assertEqual(book.active['B2'].value,'3');self.assertIsNone(book.active['S2'].value)
        self.assertEqual(book.active['Z2'].value,'有效');book.close()

    def test_snapshot_identity_and_decimal_formula_recomputed_not_trusted(self):
        result=validate_snapshot(snapshot(),'orders','store-a')
        self.assertEqual(result['quality'],'complete')
        self.assertEqual(result['metrics']['days'][0]['orders'][0]['fields']['商家预计收入（扣除运费）'],15.44)
        with self.assertRaises(DomainError):validate_snapshot(snapshot(),'orders','another-store')
        evidence={'method':'page_header','observed_store_id':'store-a','observed_at':snapshot()['collected_at'],'parts':['orders']}
        validate_identity_evidence(evidence,'store-a','orders')
        with self.assertRaises(DomainError):validate_identity_evidence(evidence,'store-a','traffic')

    def test_incomplete_days_and_unknown_cancelled_sequences_rejected(self):
        for change in (lambda d:d.update(all_complete=False),lambda d:d.update(cancelled_complete=False),
                       lambda d:d['cancelled_sequences'].append('999'),lambda d:d['orders'].append(copy.deepcopy(d['orders'][0])),
                       lambda d:d['orders'][0]['fields'].update(订单号=3802405400968131000),
                       lambda d:d['orders'][0]['fields'].update(运费实付=True),
                       lambda d:d['orders'][0]['fields'].update({'配送距离（公里）':'计算中'}),
                       lambda d:d['orders'][0]['items'][0].update(数量='计算中'),
                       lambda d:d['orders'][0]['fields'].update(佣金='加载中'),
                       lambda d:d['orders'][0]['fields'].update(商家预计收入=float('nan')),
                       lambda d:d['orders'][0]['fields'].update(日期='2026-11-25')):
            v=snapshot();change(v['metrics']['days'][0])
            with self.assertRaises(DomainError):validate_orders(v)

    def test_yesterday_extra_days_and_partial_results_rejected(self):
        for change in (lambda m:m['days'].append(copy.deepcopy(m['days'][0])),
                       lambda m:m['days'][0].update(date='2026-11-25'),
                       lambda m:m.update(errors=[{'date':'2026-11-26','code':'ORDER_LIST_INCOMPLETE'}])):
            v=snapshot();change(v['metrics'])
            with self.assertRaises(DomainError):validate_orders(v)

    def test_empty_days_require_explicit_complete_cancelled_scan(self):
        v=snapshot()
        for d in v['metrics']['days']:d.update(orders=[],cancelled_sequences=[])
        self.assertEqual(validate_orders(v)['quality'],'complete')
        v['metrics']['days'][0]['cancelled_sequences']=['1']
        with self.assertRaises(DomainError):validate_orders(v)

    def test_zero_income_and_negative_net_preserved(self):
        v=snapshot();f=v['metrics']['days'][0]['orders'][0]['fields'];f.update(商家预计收入=0,运费实付=0)
        self.assertEqual(validate_orders(v)['metrics']['days'][0]['orders'][0]['fields']['商家预计收入（扣除运费）'],0)
        f.update(商家预计收入=0.1,运费实付=0.2)
        self.assertEqual(validate_orders(v)['metrics']['days'][0]['orders'][0]['fields']['商家预计收入（扣除运费）'],-0.1)

    def test_excel_retains_all_headers_product_rows_string_ids_and_formula_safety(self):
        try:from openpyxl import load_workbook
        except ImportError:self.skipTest('openpyxl not installed in this Python')
        record=validate_orders(snapshot())['metrics']['days'][0]['orders'][0]
        record['items'][0]['商品名称']='=1+1'
        data=order_workbook([dict(record,validity='无效订单')]);book=load_workbook(BytesIO(data))
        sheet=book.active;self.assertEqual(sheet.max_row,3)
        self.assertEqual(sheet.max_column,26)
        self.assertEqual(sheet['F2'].value,'3802405400968131000');self.assertEqual(sheet['V2'].value,'000123')
        self.assertEqual(sheet['S2'].data_type,'s');self.assertEqual(sheet['Z3'].value,'无效订单')
        self.assertEqual(sheet['M2'].value,15.44);book.close()
