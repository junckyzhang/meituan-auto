import asyncio
from collections import deque
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

from scripts.command_pool import CommandPool
from scripts.chrome_worker import complete_command, serve_commands
from scripts.desktop_bridge import DesktopBridge
from scripts.existing_chrome import ExistingChromeError
from test_desktop_bridge import command as bridge_command, ORIGIN


def command(store='a', profile='Profile 2', **updates):
    return dict({'id':store+'-traffic','workspace_id':'workspace','channel_store_id':store,
                 'chrome_profile_id':profile,'source_directory':profile,'kind':'agent.collect_traffic',
                 'lease_token':store+'-lease','external_store_id':store},**updates)


class ParallelCollectionTests(IsolatedAsyncioTestCase):
    async def test_default_worker_starts_all_distinct_profiles_before_any_receipt(self):
        jobs = deque(command(str(i), f'Profile {i}') for i in range(12))
        client = Mock()
        client.claim.side_effect = lambda host: jobs.popleft() if jobs else None
        started = set()
        all_running = asyncio.Event()
        async def execute(job):
            started.add(job['source_directory'])
            if len(started) == 12:
                all_running.set()
            await asyncio.Event().wait()
        owner = Mock(execute=execute)
        worker = asyncio.create_task(serve_commands(owner, client, 'host', Mock()))
        try:
            await asyncio.wait_for(all_running.wait(), 3)
            client.post.assert_not_called()
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    async def test_two_stores_are_running_before_either_finishes_and_capacity_is_bounded(self):
        pool=CommandPool(2);started=set();both=asyncio.Event();release=asyncio.Event()
        async def run(job):
            started.add(job['channel_store_id'])
            if len(started)==2:both.set()
            await release.wait()
        pool.submit(command(),run);pool.submit(command('b','Profile 3'),run)
        try:
            await asyncio.wait_for(both.wait(),1)
            self.assertFalse(pool.available)
            with self.assertRaises(RuntimeError):pool.submit(command('c','Profile 4'),run)
            release.set()
            await asyncio.gather(*pool.tasks)
            self.assertEqual(await pool.drain(),[None,None])
            self.assertTrue(pool.available)
        finally:await pool.close()

    async def test_same_store_or_profile_keeps_its_lock_until_receipt_finishes(self):
        for second in (command(profile='Profile 3'),command('b','Profile 2'),
                       command('b','Profile 3',chrome_profile_id='Profile 2')):
            pool=CommandPool(2);entered=asyncio.Event();release=asyncio.Event();events=[]
            async def first(job):
                events.append('execute');entered.set();await release.wait();events.append('receipt')
            async def next_job(job):events.append('next')
            pool.submit(command(),first)
            try:
                await asyncio.wait_for(entered.wait(),1)
                pool.submit(second,next_job);await asyncio.sleep(.01)
                self.assertEqual(events,['execute'])
                release.set();await asyncio.gather(*pool.tasks)
                self.assertEqual(events,['execute','receipt','next'])
            finally:await pool.close()

    async def test_failed_store_receipt_does_not_abort_other_store_and_tokens_remain_isolated(self):
        pool=CommandPool(2);client=Mock();owner=Mock();release=asyncio.Event();started=asyncio.Event()
        retry={'attempts':2,'wait_seconds':60,'cause_code':'MERCHANT_HTTP_ERROR'}
        async def execute(job):
            if job['channel_store_id']=='a':
                await started.wait()
                raise ExistingChromeError('MERCHANT_HTTP_ERROR','response',collection_failure=retry)
            started.set();await release.wait();return {'observed_store_id':'b'}
        owner.execute=execute
        run=lambda job:complete_command(owner,client,'host',job)
        failed=pool.submit(command(),run);success=pool.submit(command('b','Profile 3'),run)
        try:
            await asyncio.wait_for(failed,1);self.assertFalse(success.done())
            release.set();await asyncio.wait_for(success,1)
            receipts={call.args[0]:call.args[1] for call in client.post.call_args_list}
            a=receipts['/local/browser/hosts/host/commands/a-traffic/complete']
            b=receipts['/local/browser/hosts/host/commands/b-traffic/complete']
            self.assertEqual(a['collection_failure'],retry);self.assertEqual(a['lease_token'],'a-lease')
            self.assertEqual(b,{'observed_store_id':'b','lease_token':'b-lease'})
        finally:await pool.close()

    async def test_cancellation_cleans_up_both_tasks_without_sending_false_receipts(self):
        pool=CommandPool(2);started=set();cleaned=set();both=asyncio.Event();client=Mock();owner=Mock()
        async def execute(job):
            started.add(job['id'])
            if len(started)==2:both.set()
            try:await asyncio.Event().wait()
            finally:cleaned.add(job['id'])
        owner.execute=execute
        for job in (command(),command('b','Profile 3')):
            pool.submit(job,lambda j:complete_command(owner,client,'host',j))
        await asyncio.wait_for(both.wait(),1);await pool.close()
        self.assertEqual(cleaned,{'a-traffic','b-traffic'});client.post.assert_not_called()

    async def test_poll_loop_claims_second_store_while_first_is_blocked_and_stops_at_capacity(self):
        pending=deque([command(),command('b','Profile 3'),command('c','Profile 4')])
        client=Mock();client.claim.side_effect=lambda host:pending.popleft() if pending else None
        register=Mock();owner=Mock();started=set();both=asyncio.Event()
        async def execute(job):
            started.add(job['channel_store_id'])
            if len(started)==2:both.set()
            await asyncio.Event().wait()
        owner.execute=execute
        task=asyncio.create_task(serve_commands(owner,client,'host',register,2))
        try:
            await asyncio.wait_for(both.wait(),2)
            await asyncio.sleep(.3)
            self.assertEqual(client.claim.call_count,2)
            self.assertEqual(started,{'a','b'})
            register.assert_called_once()
        finally:
            task.cancel();await asyncio.gather(task,return_exceptions=True)
        client.post.assert_not_called()

    async def test_other_store_can_finish_traffic_and_promotion_while_first_waits(self):
        pending=deque([command(),command('b','Profile 3')]);client=Mock();owner=Mock()
        client.claim.side_effect=lambda host:pending.popleft() if pending else None
        a_waiting=asyncio.Event();b_done=asyncio.Event();seen=[]
        async def execute(job):
            seen.append(job['id'])
            if job['channel_store_id']=='a':
                a_waiting.set();await asyncio.Event().wait()
            return {'observed_store_id':'b'}
        loop=asyncio.get_running_loop()
        def post(path,result):
            if '/b-traffic/' in path:
                pending.append(command('b','Profile 3',id='b-promo',kind='agent.collect_promo'))
            elif '/b-promo/' in path:loop.call_soon_threadsafe(b_done.set)
        client.post.side_effect=post;owner.execute=execute
        task=asyncio.create_task(serve_commands(owner,client,'host',Mock(),2))
        try:
            await asyncio.wait_for(b_done.wait(),3)
            self.assertTrue(a_waiting.is_set());self.assertFalse(task.done())
            self.assertEqual(seen,['a-traffic','b-traffic','b-promo'])
            self.assertEqual(client.post.call_count,2)
        finally:
            task.cancel();await asyncio.gather(task,return_exceptions=True)

    async def test_host_heartbeat_continues_when_both_slots_are_occupied(self):
        pending=deque([command(),command('b','Profile 3')]);client=Mock();owner=Mock()
        client.claim.side_effect=lambda host:pending.popleft() if pending else None
        heartbeat=asyncio.Event();registrations=[];loop=asyncio.get_running_loop()
        def register():
            registrations.append(True)
            if len(registrations)>=2:loop.call_soon_threadsafe(heartbeat.set)
        async def blocked(job):await asyncio.Event().wait()
        owner.execute=blocked
        task=asyncio.create_task(serve_commands(owner,client,'host',register,2))
        try:
            await asyncio.wait_for(heartbeat.wait(),8)
            self.assertEqual(client.claim.call_count,2)
            self.assertGreaterEqual(len(registrations),2)
        finally:
            task.cancel();await asyncio.gather(task,return_exceptions=True)

    async def test_two_profile_bridge_jobs_can_complete_in_reverse_order(self):
        bridge=DesktopBridge();a=bridge_command();b=bridge_command(source_directory='Profile 3',external_store_id='b')
        tokens=[bridge.state.pair(bridge.state.challenge(job),ORIGIN)['token'] for job in (a,b)]
        with patch('scripts.desktop_bridge.selected_profile'),patch('scripts.desktop_bridge.promotion_route',return_value=None):
            tasks=[asyncio.create_task(bridge.execute(job,None)) for job in (a,b)]
            try:
                await asyncio.sleep(.02)
                payloads=[bridge.state.dispatch(token,ORIGIN,'/poll',{'protocol':3,'supports_auto_navigation':True}) for token in tokens]
                self.assertEqual(len(bridge.state.jobs),2)
                for index in (1,0):
                    job=(a,b)[index]
                    bridge.state.dispatch(tokens[index],ORIGIN,'/complete',{'id':payloads[index]['id'],'result':{
                        'source_directory':job['source_directory'],'observed_store_id':job['external_store_id']}})
                    result=await asyncio.wait_for(tasks[index],1)
                    self.assertEqual(result['observed_store_id'],job['external_store_id'])
                    if index==1:self.assertFalse(tasks[0].done())
                self.assertFalse(bridge.state.jobs)
            finally:
                for task in tasks:task.cancel()
                await asyncio.gather(*tasks,return_exceptions=True)
