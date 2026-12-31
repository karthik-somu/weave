"""A computer's own clock and time zone, for the tests of several computers on one (tests/test_clocks.py puts this on PYTHONPATH).
$TEST_CLOCKS says by home folder how many hours a clock is off, and how many hours its time zone is from UTC. git's dates follow."""
import datetime
import json
import os
import subprocess
import time

_mine = json.loads(os.environ.get("TEST_CLOCKS") or "{}").get(os.path.realpath(os.path.expanduser("~")))
if _mine:
    _off, _zone = (3600 * x for x in _mine)
    _time, _ns, _gmtime, _strftime = time.time, time.time_ns, time.gmtime, time.strftime
    time.time = lambda: _time() + _off
    time.time_ns = lambda: _ns() + int(_off) * 10**9
    time.gmtime = lambda t=None: _gmtime(time.time() if t is None else t)
    time.localtime = lambda t=None: _gmtime((time.time() if t is None else t) + _zone)
    time.strftime = lambda f, t=None: _strftime(f, time.localtime() if t is None else t)
    _here = datetime.timezone(datetime.timedelta(seconds=_zone))

    class _Datetime(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            x = cls.fromtimestamp(time.time(), tz or _here)
            return x if tz else x.replace(tzinfo=None)

    class _Date(datetime.date):
        @classmethod
        def today(cls):
            return _Datetime.now().date()

    datetime.datetime, datetime.date = _Datetime, _Date
    _start = subprocess.Popen.__init__

    def _with_dates(self, *a, env=None, **kw):
        at = f"{int(time.time())} +0000"
        _start(self, *a, env={**(os.environ if env is None else env), "GIT_AUTHOR_DATE": at, "GIT_COMMITTER_DATE": at}, **kw)

    subprocess.Popen.__init__ = _with_dates
