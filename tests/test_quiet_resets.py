"""A browser closing a video request resets the connection; Windows asyncio logs that as a scary traceback. Only that is silenced."""
import asyncio
import types
import unittest
from unittest.mock import patch

import app


class FakeLoop:
    def __init__(self):
        self.passed = []

    def default_exception_handler(self, context):
        self.passed.append(context)


class QuietResets(unittest.TestCase):
    def test_reset_by_the_browser_is_not_logged(self):
        loop = FakeLoop()
        app.quiet_resets(loop, {'message': 'Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)',
                                'exception': ConnectionResetError(10054, 'reset by remote host')})
        self.assertEqual(loop.passed, [])

    def test_other_errors_still_reach_the_default_handler(self):
        loop = FakeLoop()
        ctx = {'message': 'boom', 'exception': ValueError('x')}
        app.quiet_resets(loop, ctx)
        app.quiet_resets(loop, {'message': 'no exception at all'})
        self.assertEqual(len(loop.passed), 2)

    def test_lifespan_installs_the_handler(self):
        fake = types.SimpleNamespace(processing_queue=types.SimpleNamespace(close=lambda: None))

        async def run():
            async with app.lifespan(fake):
                return asyncio.get_running_loop().get_exception_handler()
        with patch.object(app, 'live_store_handle', return_value=None):     # start-up must not open the repository's own data folder
            self.assertIs(asyncio.run(run()), app.quiet_resets)


if __name__ == '__main__':
    unittest.main()
