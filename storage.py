"""Safe read/modify/write operations for files shared by the desktop tools.

The lock file stays in place: deleting it would allow two processes to lock
different files. Windows byte-range locks also work on mapped SMB drives.
"""

import errno
import json
import os
import shutil
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime
from functools import wraps


_locks = {}
_locks_guard = threading.Lock()
_held = threading.local()


@contextmanager
def file_lock(path, timeout=10):
    path = os.path.normcase(os.path.realpath(os.fspath(path)))
    with _locks_guard:
        lock = _locks.setdefault(path, threading.RLock())
    if not lock.acquire(timeout=timeout):
        raise TimeoutError('Another user is saving this file. Please try again.')
    held = getattr(_held, 'paths', set())
    handle = None
    try:
        if path in held:
            yield
            return
        handle = open(path + '.lock', 'a+b')
        # msvcrt locks a byte, including when the protected file is empty.
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b'\0')
            handle.flush()
        deadline = time.monotonic() + timeout
        while True:
            try:
                handle.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError('Another user is saving this file. Please try again.') from exc
                time.sleep(0.05)
        _held.paths = held | {path}
        try:
            yield
        finally:
            _held.paths = held
            handle.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        if handle is not None:
            handle.close()
        lock.release()


def locked(path_getter):
    """Hold a file lock for the entire operation, including its reads."""
    def decorate(func):
        @wraps(func)
        def wrapped(*args, **kwargs):
            path = path_getter(*args, **kwargs)
            if not path:
                return func(*args, **kwargs)
            with file_lock(path):
                return func(*args, **kwargs)
        return wrapped
    return decorate


@contextmanager
def atomic_output(path):
    """Write beside the destination and replace it only after a complete save."""
    path = os.path.abspath(os.fspath(path))
    fd, temporary = tempfile.mkstemp(prefix='.' + os.path.basename(path) + '.',
                                     suffix=os.path.splitext(path)[1],
                                     dir=os.path.dirname(path))
    os.close(fd)
    try:
        yield temporary
        if os.path.exists(path):
            shutil.copymode(path, temporary)
        with open(temporary, 'rb') as saved:
            os.fsync(saved.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def file_version(path):
    stat = os.stat(path)
    return stat.st_mtime_ns, stat.st_size


def save_workbook(workbook, path, expected_version=None):
    with atomic_output(path) as temporary:
        workbook.save(temporary)
        if expected_version is not None and file_version(path) != expected_version:
            raise ValueError('The Excel file has been modified by another user. Please refresh and try again.')


def json_default(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    # MongoDB may add ObjectId values to notification records.
    from bson import ObjectId
    if isinstance(value, ObjectId):
        return str(value)
    raise TypeError(f'Cannot serialize {type(value).__name__}')


def read_json(path, default_factory=dict):
    try:
        with open(path, 'r', encoding='utf-8') as source:
            result = json.load(source)
    except FileNotFoundError:
        return default_factory()
    if not isinstance(result, type(default_factory())):
        raise ValueError(f'Unexpected data format in {os.path.basename(path)}')
    return result


def write_json(path, value):
    with file_lock(path):
        with atomic_output(path) as temporary:
            with open(temporary, 'w', encoding='utf-8') as target:
                json.dump(value, target, indent=2, default=json_default)


def update_json(path, change, default_factory=dict):
    with file_lock(path):
        value = read_json(path, default_factory)
        result = change(value)
        write_json(path, value)
        return result
