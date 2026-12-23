"""File manager pieces that only Windows has: drives, known folders and the Recycle Bin."""
import ctypes
import os
from ctypes import wintypes

from ..util import ApiError
from . import paths

DRIVE_FIXED, DRIVE_CDROM, DRIVE_NO_ROOT = 3, 5, 1


def drives():
    """[(letter with colon, label, type)] of the drives that are ready."""
    k = ctypes.windll.kernel32
    mask, out = k.GetLogicalDrives(), []
    old = ctypes.c_uint32()
    k.SetThreadErrorMode(1, ctypes.byref(old))   # no "insert a disk" box for an empty card reader
    try:
        for i in range(26):
            if not mask >> i & 1:
                continue
            d = '%s:' % chr(65 + i)
            t = k.GetDriveTypeW(d + '\\')
            if t == DRIVE_NO_ROOT:
                continue
            label = ctypes.create_unicode_buffer(261)
            if not k.GetVolumeInformationW(d + '\\', label, 261, None, None, None, None, 0) and t != 4:
                continue   # empty card reader or DVD drive (a network drive, 4, may just be asleep)
            out.append((d, label.value, t))
    finally:
        k.SetThreadErrorMode(old.value, None)
    return out


_FOLDERS = (('Desktop', 'Desktop', 'desktop'), ('Documents', 'Personal', 'documents'),
            ('Downloads', '{374DE290-123F-4565-9164-39C4925E467B}', 'downloads'), ('Music', 'My Music', 'music'),
            ('Pictures', 'My Pictures', 'pictures'), ('Videos', 'My Video', 'videos'))


def places():
    """Home, the known folders (which OneDrive may have moved) and the drives."""
    import winreg
    home = os.path.expanduser('~')
    out = [{'name': 'Home', 'path': paths.to_api(home), 'icon': 'home'}]
    for name, value, icon in _FOLDERS:
        p = os.path.join(home, name)
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as k:
                p = winreg.ExpandEnvironmentStrings(winreg.QueryValueEx(k, value)[0])
        except OSError:
            pass
        if os.path.isdir(p):
            out.append({'name': name, 'path': paths.to_api(p), 'icon': icon})
    out.append({'name': 'This PC', 'path': paths.ROOT, 'icon': 'computer'})
    for d, label, t in drives():
        out.append({'name': '%s (%s)' % (label or ('Network Drive' if t == 4 else 'Local Disk'), d), 'path': '/' + d,
                    'icon': 'computer'})
    return out


class _FileOp(ctypes.Structure):
    _fields_ = [('hwnd', wintypes.HWND), ('wFunc', wintypes.UINT), ('pFrom', wintypes.LPCVOID), ('pTo', wintypes.LPCVOID),
                ('fFlags', ctypes.c_ushort), ('fAnyOperationsAborted', wintypes.BOOL), ('hNameMappings', wintypes.LPVOID),
                ('lpszProgressTitle', wintypes.LPCWSTR)]


def recycle(native):
    """Move to the Recycle Bin. Only local drives have one: elsewhere Windows would silently delete for good."""
    drive = os.path.splitdrive(native)[0]
    if ctypes.windll.kernel32.GetDriveTypeW(drive + '\\') != DRIVE_FIXED:
        raise ApiError(400, '%s has no Recycle Bin. Use Delete Permanently instead.' % drive)
    os.lstat(native)   # a clear "not found" instead of a shell error number
    src = ctypes.create_unicode_buffer(native + '\0')   # ends with two NULs: a list of one
    # FO_DELETE; silent, no questions, keep an undo (= Recycle Bin), no error boxes
    op = _FileOp(None, 3, ctypes.addressof(src), None, 0x0004 | 0x0010 | 0x0040 | 0x0400, False, None, None)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc or op.fAnyOperationsAborted:
        if rc in (0x78, 5, 32):
            raise PermissionError(13, 'in use, or not allowed', native)
        raise ApiError(400, 'Windows could not move it to the Recycle Bin (error 0x%X). It may be open in a program.' % rc)
    return {'trashed': paths.to_api(native), 'as': os.path.basename(native)}
