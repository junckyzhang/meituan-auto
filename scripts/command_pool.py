"""Bound desktop work while preserving store/profile ownership through receipt."""
import asyncio
from contextlib import AsyncExitStack


class CommandPool:
    def __init__(self, limit=2):
        if type(limit) is not int or not 1 <= limit <= 8:
            raise ValueError('concurrency must be between 1 and 8')
        self.limit = limit
        self.tasks = set()
        self.locks = {}

    @property
    def available(self):
        # Completed tasks are drained before admitting new claims.
        return len(self.tasks) < self.limit

    def submit(self, command, handler):
        if not self.available:
            raise RuntimeError('command pool is full')
        task = asyncio.create_task(self._run(command, handler))
        self.tasks.add(task)
        return task

    async def _run(self, command, handler):
        keys = {('store', str(command['workspace_id']), str(command['channel_store_id'])),
                ('profile', str(command['chrome_profile_id']))}
        if command.get('source_directory'):
            keys.add(('desktop', command['source_directory']))
        else:
            # Legacy managed verification can update a shared identity-rule file.
            keys.add(('managed-identity',))
        async with AsyncExitStack() as stack:
            for key in sorted(keys):
                await stack.enter_async_context(self.locks.setdefault(key, asyncio.Lock()))
            return await handler(command)

    async def drain(self):
        done = {task for task in self.tasks if task.done()}
        results = await asyncio.gather(*done, return_exceptions=True)
        self.tasks.difference_update(done)
        return results

    async def close(self):
        # Cancel browser work and await its cleanup before closing the bridge.
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.tasks.clear()
