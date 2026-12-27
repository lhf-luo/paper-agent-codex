"""Keep remembered local Zotero grants in the current Windows user's credential set."""

import ctypes as ct
import logging
import os
from ctypes import wintypes as wt
from functools import cache

CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168


class _Credential(ct.Structure):
    _fields_ = [
        ("Flags", wt.DWORD),
        ("Type", wt.DWORD),
        ("TargetName", wt.LPWSTR),
        ("Comment", wt.LPWSTR),
        ("LastWritten", wt.FILETIME),
        ("CredentialBlobSize", wt.DWORD),
        ("CredentialBlob", ct.c_void_p),
        ("Persist", wt.DWORD),
        ("AttributeCount", wt.DWORD),
        ("Attributes", ct.c_void_p),
        ("TargetAlias", wt.LPWSTR),
        ("UserName", wt.LPWSTR),
    ]


@cache
def _api():
    adv = ct.WinDLL("advapi32.dll", use_last_error=True)
    ptr = ct.POINTER(_Credential)
    adv.CredReadW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ct.POINTER(ptr)]
    adv.CredReadW.restype = wt.BOOL
    adv.CredWriteW.argtypes = [ptr, wt.DWORD]
    adv.CredWriteW.restype = wt.BOOL
    adv.CredDeleteW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD]
    adv.CredDeleteW.restype = wt.BOOL
    adv.CredFree.argtypes = [ct.c_void_p]
    adv.CredFree.restype = None
    return adv


def _target(server):
    # Credential names are case-insensitive. Zotero database IDs are not.
    return "Paper Agent/Zotero/" + server.encode("utf8").hex()


def read(server):
    if os.name != "nt":
        return None
    try:
        api = _api()
        ptr = ct.POINTER(_Credential)()
        if not api.CredReadW(_target(server), CRED_TYPE_GENERIC, 0, ct.byref(ptr)):
            if ct.get_last_error() == ERROR_NOT_FOUND:
                return None
            raise ct.WinError(ct.get_last_error())
        try:
            size = ptr.contents.CredentialBlobSize
            if not size or not ptr.contents.CredentialBlob:
                return None
            key = ct.string_at(ptr.contents.CredentialBlob, size).decode("utf-16-le")
            return (
                key
                if key.isascii() and key.isprintable() and not key.isspace()
                else None
            )
        finally:
            api.CredFree(ptr)
    except (OSError, UnicodeError):
        logging.warning("无法读取 Windows 凭据管理器，将请求 Zotero 授权。")
        return None


def remember(server, key):
    if os.name != "nt":
        return
    blob = ct.create_string_buffer(key.encode("utf-16-le"))
    credential = _Credential(
        Type=CRED_TYPE_GENERIC,
        TargetName=_target(server),
        UserName="Paper Agent",
        CredentialBlobSize=ct.sizeof(blob) - 1,
        CredentialBlob=ct.addressof(blob),
        Persist=CRED_PERSIST_LOCAL_MACHINE,
    )
    try:
        if not _api().CredWriteW(ct.byref(credential), 0):
            raise ct.WinError(ct.get_last_error())
    except OSError:
        logging.warning("无法保存 Windows 凭据，本次 Zotero 授权仅在当前进程复用。")
    finally:
        ct.memset(blob, 0, ct.sizeof(blob))


def forget(server, rejected):
    """Do not delete a replacement grant saved by another process."""
    if read(server) != rejected:
        return
    try:
        if not _api().CredDeleteW(_target(server), CRED_TYPE_GENERIC, 0):
            if ct.get_last_error() != ERROR_NOT_FOUND:
                raise ct.WinError(ct.get_last_error())
    except OSError:
        logging.warning("无法从 Windows 凭据管理器删除失效的 Zotero 授权。")
