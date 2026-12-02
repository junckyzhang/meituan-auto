import asyncio
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch
from uuid import uuid4

from scripts.desktop_bridge import BridgeState, DesktopBridge, binding_key
from scripts.existing_chrome import ExistingChromeError
from scripts.chrome_worker import ChromeOwner, BrowserError
from test_collection import identity_evidence

ORIGIN = 'chrome-extension://' + 'a'*32


def command(**changes):
    data = {key: str(uuid4()) for key in ('workspace_id', 'channel_store_id', 'chrome_profile_id', 'cookie_id')}
    data.update(kind='verify', source_directory='Profile 2', chrome_profile_name='重庆001',
                platform='meituan', external_store_id='12345')
    return dict(data, **changes)


class BridgeStateTests(unittest.TestCase):
    def setUp(self):
        self.state = BridgeState()
        self.command = command()
        self.nonce = self.state.challenge(self.command)
        self.client = self.state.pair(self.nonce, ORIGIN)

    def job(self):
        job = {'payload': {'id': 'job'}, 'claimed': False, 'expires': time.monotonic()+60,
               'done': threading.Event(), 'result': None}
        self.state.jobs[binding_key(self.command)] = job
        return job

    def test_order_progress_requires_active_claim_and_forwards_only_the_bound_order(self):
        job=self.job()
        job['payload'].update(kind='agent.collect_orders',expected_store_id='12345')
        job['save_progress']=Mock(return_value={'saved':True})
        data=dict(id='job',phase='expanded',revision=2,order={'fields':{'订单序号':'15'}},error_code=None,observed_store_id='12345')
        def submit(**changes):
            return self.state.dispatch(self.client['token'],ORIGIN,'/order-progress',dict(data,**changes))
        with self.assertRaises(ValueError):submit()
        job['claimed']=True
        with self.assertRaises(ValueError):submit(id='old')
        self.assertEqual(submit(channel_store_id='ignored'),{'saved':True})
        job['save_progress'].assert_called_once_with({k:v for k,v in data.items() if k!='id'})
        job['done'].set()
        with self.assertRaises(ValueError):submit()

    def test_missing_workbench_route_commits_local_xlsx_and_later_progress_uploads(self):
        from io import BytesIO
        from urllib.error import HTTPError
        from openpyxl import load_workbook
        from scripts.chrome_worker import Client,write_order_progress
        from scripts.desktop_bridge import OrderProgressError
        from test_orders import order
        command=dict(self.command,id=str(uuid4()),lease_token='lease',payload={'target_date':'2026-11-26'})
        client=Client('http://127.0.0.1:8000','token')
        client.transport.opener=Mock()
        data=dict(id='job',order=order(sequence='15'),phase='card',revision=1,error_code=None,observed_store_id='12345')
        job=self.job();job.update(claimed=True)
        job['payload'].update(kind='agent.collect_orders',expected_store_id='12345')
        def submit(**changes):
            return self.state.dispatch(self.client['token'],ORIGIN,'/order-progress',dict(data,**changes))
        def reject(code,body):
            return HTTPError('http://localhost',code,'error',{},BytesIO(json.dumps(body).encode()))
        with tempfile.TemporaryDirectory() as folder:
            job['save_progress']=lambda item:write_order_progress(client,Path(folder).resolve(),str(uuid4()),command,item)
            client.transport.opener.open.side_effect=reject(404,{'detail':'Not Found'})
            receipt=submit()
            self.assertFalse(receipt['saved'])
            self.assertEqual(receipt['cause'],'ORDER_PROGRESS_API_UNAVAILABLE')
            target=Path(receipt['local_file'])
            self.assertEqual(target.name,'订单-15.xlsx')
            book=load_workbook(target);header,row,*_=book.active.values;book.close()
            cells=dict(zip(header,row))
            self.assertEqual(cells['订单序号'],'15')
            self.assertEqual(cells['货号'],'000123')
            self.assertEqual(cells['采集阶段'],'已识别订单卡片')
            client.transport.opener.open.side_effect=reject(503,{'code':'DATABASE_UNAVAILABLE'})
            self.assertEqual(submit(revision=2,phase='expanded')['local_file'],str(target))
            self.assertEqual(submit()['cause'],'DATABASE_UNAVAILABLE')
            self.assertEqual(client.transport.opener.open.call_count,2)
            book=load_workbook(target);header,row,*_=book.active.values;book.close()
            self.assertEqual(dict(zip(header,row))['采集阶段'],'已读取第一轮字段')
            client.transport.opener.open.side_effect=None
            client.transport.opener.open.return_value=BytesIO(b'{"saved":true}')
            self.assertEqual(submit(revision=3),{'saved':True})
            client.transport.opener.open.side_effect=reject(409,{'code':'BROWSER_LEASE_EXPIRED'})
            with self.assertRaisesRegex(OrderProgressError,'BROWSER_LEASE_EXPIRED'):submit(revision=4)
            with self.assertRaisesRegex(OrderProgressError,'STORE_MISMATCH'):submit(observed_store_id='other')

    def test_write_capability_and_single_use_server_permission(self):
        job=self.job();job['payload'].update(kind='agent.promotion_write');job['authorize_write']=Mock(return_value={'permitted':True})
        call=lambda path,data:self.state.dispatch(self.client['token'],ORIGIN,path,data)
        self.assertEqual(call('/poll',{'protocol':3,'supports_promotion_write':True})['kind'],'agent.promotion_write')
        self.assertEqual(call('/authorize-write',{'id':'job'}),{'permitted':True})
        with self.assertRaises(ValueError):call('/authorize-write',{'id':'job'})
        job['authorize_write'].assert_called_once()
        old=self.job();old['payload']['kind']='agent.promotion_write'
        self.assertIsNone(call('/poll',{'protocol':3}))
        self.assertEqual(old['result']['error_code'],'DESKTOP_EXTENSION_UPDATE_REQUIRED')

    def test_profile_routed_pair_is_single_use_and_revokes_old_token(self):
        self.assertTrue(self.state.connected(self.command))
        self.assertFalse(self.state.connected(dict(self.command, source_directory='Profile 1')))
        self.assertFalse(self.state.connected(dict(self.command, channel_store_id=str(uuid4()))))
        self.assertEqual(self.client['source_directory'], 'Profile 2')
        with self.assertRaises(ValueError):
            self.state.pair(self.nonce, ORIGIN)
        self.state.pair(self.state.challenge(self.command), ORIGIN)
        with self.assertRaises(ValueError):
            self.state.dispatch(self.client['token'], ORIGIN, '/poll', {'protocol':3})

    def test_other_extension_token_or_store_cannot_claim_or_complete(self):
        job = self.job()
        for token, origin in [('wrong', ORIGIN), (self.client['token'], 'chrome-extension://'+'b'*32)]:
            with self.assertRaises(ValueError):
                self.state.dispatch(token, origin, '/poll', {'protocol':3})
        other = self.state.pair(self.state.challenge(command(source_directory='Profile 1')), ORIGIN)
        self.assertIsNone(self.state.dispatch(other['token'], ORIGIN, '/poll', {'protocol':3}))
        with self.assertRaises(ValueError):
            self.state.dispatch(other['token'], ORIGIN, '/complete', {'id': 'job', 'result': {}})
        self.assertFalse(job['done'].is_set())

    def test_claim_once_receipt_idempotent_expired_job_never_replayed(self):
        job = self.job()
        dispatch = lambda path, data: self.state.dispatch(self.client['token'], ORIGIN, path, data)
        self.assertEqual(dispatch('/poll', {'protocol':3}), {'id': 'job'})
        self.assertIsNone(dispatch('/poll', {'protocol':3}))
        with self.assertRaises(ValueError):
            dispatch('/complete', {'id': 'old-job', 'result': {}})
        dispatch('/complete', {'id': 'job', 'result': {'first': True}})
        dispatch('/complete', {'id': 'job', 'result': {'first': False}})
        self.assertEqual(job['result'], {'first': True})
        self.assertFalse(dispatch('/active', {'id': 'job'})['active'])
        job['expires'] = time.monotonic()-1
        with self.assertRaises(ValueError):
            dispatch('/complete', {'id': 'job', 'result': {}})

    def test_expired_challenge_and_stale_heartbeat_fail(self):
        nonce = self.state.challenge(self.command)
        self.state.pairs[nonce]['expires'] = time.monotonic()-1
        with self.assertRaises(ValueError):
            self.state.pair(nonce, ORIGIN)
        next(iter(self.state.clients.values()))['seen'] -= 20
        self.assertFalse(self.state.connected(self.command))

    def test_old_extensions_cannot_claim_header_tasks(self):
        for protocol in (None,1,2):
            job = self.job()
            self.assertIsNone(self.state.dispatch(self.client['token'], ORIGIN, '/poll', {'protocol':protocol}))
            self.assertFalse(job['claimed'])
            self.assertTrue(job['done'].is_set())
            self.assertEqual(job['result']['error_code'], 'DESKTOP_EXTENSION_UPDATE_REQUIRED')

    def test_automatic_jobs_require_navigation_support(self):
        job=self.job();job['payload']['automatic_navigation']=True
        self.assertIsNone(self.state.dispatch(self.client['token'],ORIGIN,'/poll',{'protocol':3}))
        self.assertEqual(job['result']['error_code'],'DESKTOP_EXTENSION_UPDATE_REQUIRED')
        job=self.job();job['payload']['automatic_navigation']=True
        result=self.state.dispatch(self.client['token'],ORIGIN,'/poll',{'protocol':3,'supports_auto_navigation':True})
        self.assertTrue(result['automatic_navigation'])


class DesktopExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def test_collection_retry_failure_survives_the_extension_bridge(self):
        bridge,run=DesktopBridge(),command(kind='agent.collect_promo')
        token=bridge.state.pair(bridge.state.challenge(run),ORIGIN)['token']
        failure={'attempts':3,'wait_seconds':[40,40,30],'cause_code':'COLLECTION_TIMEOUT'}
        with patch('scripts.desktop_bridge.selected_profile'),patch('scripts.desktop_bridge.promotion_route',return_value=None):
            task=asyncio.create_task(bridge.execute(run,None));await asyncio.sleep(.01)
            payload=bridge.state.dispatch(token,ORIGIN,'/poll',{'protocol':3,'supports_auto_navigation':True})
            self.assertGreaterEqual(payload['duration_seconds'],180)
            bridge.state.dispatch(token,ORIGIN,'/complete',{'id':payload['id'],'result':{
                'error_code':'COLLECTION_TIMEOUT','error_stage':'response','collection_failure':failure}})
            with self.assertRaises(ExistingChromeError) as caught:await task
            self.assertEqual(caught.exception.collection_failure,failure)
            self.assertEqual(caught.exception.stage,'response')
            self.assertFalse(bridge.state.jobs)

    async def test_private_route_is_delivered_only_to_its_paired_promotion_job(self):
        route='https://shangoue.meituan.com/#https://waimaieapp.meituan.com/ad/v1/rpc?bsid=test-only#/subapp/isomor_sg_onestop/pages/onestop/index'
        bridge,run=DesktopBridge(),command(kind='agent.collect_promo')
        token=bridge.state.pair(bridge.state.challenge(run),ORIGIN)['token']
        with patch('scripts.desktop_bridge.selected_profile'),patch('scripts.desktop_bridge.promotion_route',return_value=route) as configured:
            task=asyncio.create_task(bridge.execute(run,None));await asyncio.sleep(.01)
            payload=bridge.state.dispatch(token,ORIGIN,'/poll',{'protocol':3,'supports_auto_navigation':True})
            self.assertEqual(payload['promotion_url'],route);self.assertTrue(payload['automatic_navigation'])
            configured.assert_called_once_with(run)
            bridge.state.dispatch(token,ORIGIN,'/complete',{'id':payload['id'],'result':{'observed_store_id':'12345','source_directory':'Profile 2'}})
            result=await task
            self.assertNotIn('promotion_url',result);self.assertFalse(bridge.state.jobs)

    async def test_pair_opens_only_exact_profile_connection_page_then_claims(self):
        bridge, run = DesktopBridge(), command()
        token = None
        def open_url(source, url):
            nonlocal token
            self.assertEqual(source, 'Profile 2')
            self.assertTrue(url.startswith('http://127.0.0.1:18765/connect#'))
            token = bridge.state.pair(url.split('#')[1], ORIGIN)['token']
        async def extension():
            while token is None:
                await asyncio.sleep(.01)
            while True:
                job = bridge.state.dispatch(token, ORIGIN, '/poll', {'protocol':3,'supports_auto_navigation':True})
                if job:
                    bridge.state.dispatch(token, ORIGIN, '/complete', {'id': job['id'], 'result': {
                        'source_directory': 'Profile 2', 'observed_store_id': '12345'}})
                    return
                await asyncio.sleep(.01)
        with patch('scripts.desktop_bridge.selected_profile'), patch('scripts.desktop_bridge.open_profile_url', side_effect=open_url) as opener:
            _, result = await asyncio.gather(extension(), bridge.execute(run, None))
            opener.assert_called_once()
            self.assertEqual(result['observed_store_id'], '12345')
            self.assertFalse(bridge.state.jobs)

    async def test_cancelled_operation_disappears_so_extension_stops(self):
        bridge, run = DesktopBridge(), command()
        token = bridge.state.pair(bridge.state.challenge(run), ORIGIN)['token']
        with patch('scripts.desktop_bridge.selected_profile'), patch('scripts.desktop_bridge.open_profile_url') as opener:
            task = asyncio.create_task(bridge.execute(run, None))
            await asyncio.sleep(.01)
            payload = bridge.state.dispatch(token, ORIGIN, '/poll', {'protocol':3,'supports_auto_navigation':True})
            self.assertIsNotNone(payload)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertFalse(bridge.state.jobs)
            with self.assertRaises(ValueError):
                bridge.state.dispatch(token, ORIGIN, '/active', {'id': payload['id']})
            opener.assert_not_called()

    async def test_header_evidence_is_saved_per_profile_and_never_reused_as_authorization(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            bridge = MagicMock(execute=AsyncMock())
            owner = ChromeOwner(MagicMock(), root, {}, desktop_bridge=bridge)
            owner.identity_path.write_text('broken old global DOM rules')
            run = command()
            record = owner.profile_path(run).parent / 'profile-identity.json'
            bridge.execute.return_value = {'source_directory':'Profile 2','observed_store_id':'12345',
                                           'identity_evidence':identity_evidence('12345',parts=[])}
            result = await owner.execute(run)
            self.assertEqual(result['identity_evidence']['method'], 'page_header')
            saved = json.loads(record.read_text())
            self.assertEqual(saved['source_directory'], 'Profile 2')
            self.assertEqual(saved['channel_store_id'], run['channel_store_id'])
            self.assertEqual(saved['status'], 'verified')
            self.assertEqual(owner.identity_path.read_text(), 'broken old global DOM rules')
            bridge.execute.return_value = {'source_directory':'Profile 2','observed_store_id':'99999',
                                           'identity_evidence':identity_evidence('99999')}
            with self.assertRaisesRegex(BrowserError, 'STORE_MISMATCH'):
                await owner.execute(dict(run,kind='agent.collect_traffic'))
            self.assertEqual(json.loads(record.read_text())['status'], 'unverified')
            owner.playwright.chromium.launch.assert_not_called()

    async def test_desktop_failure_persists_filtered_comparison_without_overwriting_binding(self):
        diagnostic={'expected_store_id':'12345','part':'header','candidates':[
            {'source':'page_header','field':'store_id','value':'67890'}]}
        with tempfile.TemporaryDirectory() as temp:
            bridge=MagicMock(execute=AsyncMock(side_effect=ExistingChromeError('STORE_MISMATCH','identity',diagnostic)))
            owner=ChromeOwner(MagicMock(),Path(temp).resolve(),{},desktop_bridge=bridge)
            run=command()
            with self.assertRaises(ExistingChromeError) as caught:
                await owner.execute(run)
            self.assertEqual(caught.exception.identity_diagnostic,diagnostic)
            record=json.loads((owner.profile_path(run).parent/'profile-identity.json').read_text())
            self.assertEqual(record['identity_diagnostic'],diagnostic)
            self.assertEqual(record['external_store_id'],'12345')
            self.assertEqual(record['source_directory'],'Profile 2')
