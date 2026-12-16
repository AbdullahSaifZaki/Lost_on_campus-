"""Run unittest with the psycopg-compatible event loop documented in test_matching."""

import asyncio
import sys
import unittest
import warnings

if __name__ == "__main__":
    if sys.platform == "win32":
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    unittest.main(module=None)
