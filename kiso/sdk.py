"""Async facade and tools for embedding a Kiso session in another application."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator

from .agent import Agent
from .types import Result, Tool
from .util import KisoError


def tool(name: str, description: str, schema: dict):
    """Decorate a synchronous function that accepts a validated arguments dict."""

    def decorate(fn):
        fn.kiso_tool = Tool(name, description, schema)
        return fn

    return decorate


def register(agent: Agent, *functions):
    for fn in functions:
        if not hasattr(fn, "kiso_tool"):
            raise KisoError("Use the @tool decorator or Agent.register_tool()")
        agent.register_tool(fn.kiso_tool, fn)
    return agent


class AsyncAgent:
    """A single conversation. Stream events with async for, or await its Result.

    Synchronous tool and provider callbacks run on a worker thread. Callers can
    provide async approval and question callbacks via the *_async arguments.
    """

    def __init__(self, *args, approve_async=None, ask_async=None, **kwargs):
        self._approve = approve_async
        self._ask = ask_async
        self._lock = asyncio.Lock()
        self.session = Agent(*args, **kwargs)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.close()

    async def close(self):
        self.interrupt()
        async with self._lock:
            await asyncio.to_thread(self.session.close)

    def interrupt(self):
        self.session.interrupt()

    def _callbacks(self, loop):
        def sync(fn):
            def invoke(*args):
                future = asyncio.run_coroutine_threadsafe(fn(*args), loop)
                while True:
                    try:
                        return future.result(timeout=0.1)
                    except TimeoutError:
                        if future.done():
                            return future.result()
                        if self.session.cancel.is_set():
                            future.cancel()
                            self.session.check_cancelled()

            return invoke

        if self._approve:
            self.session.approve = sync(self._approve)
        if self._ask:
            self.session.ask = sync(self._ask)

    async def query(
        self, prompt, *, media=None, manual=True, workflow=None, read_only=False
    ) -> Result:
        return await self._turn(
            prompt, media=media, manual=manual, workflow=workflow, read_only=read_only
        )

    async def _turn(self, prompt, *, sink=None, **options):
        # The producer owns the lock. A caller may keep its iterator after the
        # result and immediately switch models or start the next turn.
        async with self._lock:
            loop = asyncio.get_running_loop()
            self._callbacks(loop)
            old = self.session._emit

            def forward(item):
                old(item)
                loop.call_soon_threadsafe(sink, item)

            if sink is not None:
                self.session._emit = forward
            try:
                task = asyncio.create_task(asyncio.to_thread(self.session.query, prompt, **options))
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                self.interrupt()
                with contextlib.suppress(Exception):
                    await task
                raise
            finally:
                if sink is not None:
                    self.session._emit = old

    async def stream(
        self, prompt, *, media=None, manual=True, workflow=None, read_only=False
    ) -> AsyncIterator[dict]:
        queue = asyncio.Queue()

        async def produce():
            try:
                await self._turn(
                    prompt,
                    sink=queue.put_nowait,
                    media=media,
                    manual=manual,
                    workflow=workflow,
                    read_only=read_only,
                )
            finally:
                queue.put_nowait(None)

        task = asyncio.create_task(produce())
        try:
            while (item := await queue.get()) is not None:
                yield item
        finally:
            if task.done():
                await task
            else:
                # Cancelling a queued stream must not interrupt another turn.
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.shield(task)

    async def _local(self, method, *args, **kwargs):
        # A cancelled caller must not release the session while the worker is
        # still using the database or finishing a confirmed file operation.
        async with self._lock:
            task = asyncio.create_task(asyncio.to_thread(method, *args, **kwargs))
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                with contextlib.suppress(Exception):
                    await task
                raise

    async def project_map(self, query="", *, limit=60):
        return await self._local(self.session.project_map, query, limit=limit)

    async def preview_file(self, path, first=1, last=None):
        return await self._local(self.session.preview_file, path, first, last)

    async def search_history(self, query, *, current_only=False, limit=30):
        return await self._local(
            self.session.search_history, query, current_only=current_only, limit=limit
        )

    async def undo_file(self, path, *, dry_run=True, revision=None):
        return await self._local(self.session.undo_file, path, dry_run=dry_run, revision=revision)

    async def diff(self, checkpoint=None):
        return await self._local(self.session.diff, checkpoint)

    async def switch_model(self, model=None, *, backend=None, literal=False):
        async with self._lock:
            return await asyncio.to_thread(
                self.session.switch_model, model, backend=backend, literal=literal
            )

    async def switch_provider(self, route, provider=None):
        async with self._lock:
            return await asyncio.to_thread(self.session.switch_provider, route, provider)


async def query_stream(
    prompt, *, media=None, manual=True, workflow=None, read_only=False, **kwargs
):
    async with AsyncAgent(**kwargs) as session:
        stream = session.stream(
            prompt, media=media, manual=manual, workflow=workflow, read_only=read_only
        )
        async with contextlib.aclosing(stream):
            async for event in stream:
                yield event
