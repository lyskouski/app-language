# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""
Files through the Storage Access Framework (ACTION_OPEN_DOCUMENT / ACTION_CREATE_DOCUMENT).

Since Android 10 (scoped storage) an application sees only its own files on the shared storage,
and READ_EXTERNAL_STORAGE gives nothing on Android 13+. The system picker grants access to any
document the user chooses (local folders, SD card, cloud providers) without storage permissions.
A picked document is a content:// URI, not a path: it is read through its file descriptor.
"""

import importlib
import logging
import os
import shutil
import threading

from kivy.utils import platform

logger = logging.getLogger(__name__)


URI_PREFIX = 'content://'
_REQUEST_OPEN = 0x7411
_REQUEST_CREATE = 0x7412
_RESULT_OK = -1
_PICKED_DIR = 'picked'

_pending = {}
_bound = False


def is_available() -> bool:
    return platform == 'android'


def is_uri(path: str) -> bool:
    return (path or '').startswith(URI_PREFIX)


def open_file(callback):
    """Ask for an existing document; callback receives a local copy's path or None (runs in a background thread)."""
    Intent = _autoclass('android.content.Intent')
    intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
    intent.addCategory(Intent.CATEGORY_OPENABLE)
    # Providers rarely know the MIME type of e.g. FB2/MOBI/DjVu: any file is offered, the extension is checked later
    intent.setType('*/*')
    _start(intent, _REQUEST_OPEN, _copy_to_cache, callback)


def save_file(default_name: str, callback, mime_type: str = 'application/json'):
    """Ask for a target document; callback receives its content:// URI or None (runs in a background thread)."""
    Intent = _autoclass('android.content.Intent')
    intent = Intent(Intent.ACTION_CREATE_DOCUMENT)
    intent.addCategory(Intent.CATEGORY_OPENABLE)
    intent.setType(mime_type)
    intent.putExtra(Intent.EXTRA_TITLE, default_name)
    _start(intent, _REQUEST_CREATE, lambda uri: uri.toString(), callback)


def write_uri(uri: str, source_path: str):
    """Copy a local file into a document picked with save_file."""
    resolver = _activity().getContentResolver()
    Uri = _autoclass('android.net.Uri')
    descriptor = resolver.openFileDescriptor(Uri.parse(uri), 'wt')
    if descriptor is None:
        raise OSError(f'Unable to write {uri}')
    with os.fdopen(descriptor.detachFd(), 'wb') as target, open(source_path, 'rb') as source:
        shutil.copyfileobj(source, target)


def display_name(uri: str) -> str:
    """Human readable name of a document (the URI itself is opaque)."""
    try:
        return _query_name(_autoclass('android.net.Uri').parse(uri)) or uri
    except Exception:
        return uri


def _start(intent, request_code: int, resolve, callback):
    global _bound
    if not _bound:
        importlib.import_module('android').activity.bind(on_activity_result=_on_activity_result)
        _bound = True
    _pending[request_code] = (resolve, callback)
    _activity().startActivityForResult(intent, request_code)


def _on_activity_result(request_code, result_code, intent):
    entry = _pending.pop(request_code, None)
    if entry is None:
        return
    resolve, callback = entry
    uri = intent.getData() if (result_code == _RESULT_OK and intent is not None) else None
    # Copying a book may take a while: leave the Android UI thread
    threading.Thread(target=_finish, args=(uri, resolve, callback), daemon=True).start()


def _finish(uri, resolve, callback):
    result = None
    try:
        if uri is not None:
            result = resolve(uri)
    except Exception as e:
        logger.warning(f"Picked document is not accessible: {e}")
    callback(result)


def _copy_to_cache(uri) -> str:
    """Parsers work with paths (and detect the format by extension): the document is copied with its name."""
    activity = _activity()
    folder = os.path.join(activity.getCacheDir().getAbsolutePath(), _PICKED_DIR)
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder, exist_ok=True)
    name = os.path.basename(_query_name(uri) or 'document')
    target = os.path.join(folder, name)
    descriptor = activity.getContentResolver().openFileDescriptor(uri, 'r')
    if descriptor is None:
        raise OSError(f'Unable to read {uri.toString()}')
    with os.fdopen(descriptor.detachFd(), 'rb') as source, open(target, 'wb') as copy:
        shutil.copyfileobj(source, copy)
    return target


def _query_name(uri) -> str:
    OpenableColumns = _autoclass('android.provider.OpenableColumns')
    cursor = _activity().getContentResolver().query(uri, None, None, None, None)
    if cursor is None:
        return ''
    try:
        if cursor.moveToFirst():
            index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
            if index >= 0:
                return cursor.getString(index) or ''
    finally:
        cursor.close()
    return ''


def _activity():
    return _autoclass('org.kivy.android.PythonActivity').mActivity


def _autoclass(name: str):
    return importlib.import_module('jnius').autoclass(name)
