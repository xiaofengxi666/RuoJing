"""Win32 job and token support for sandbox.py."""

import asyncio
import ctypes as ct
import os
import stat
import subprocess
import sys
import weakref
from asyncio import windows_events, windows_utils
from contextlib import ExitStack, contextmanager
from ctypes import wintypes as w
from pathlib import Path

import _winapi

_kernel = ct.WinDLL("kernel32", use_last_error=True)
_security = ct.WinDLL("advapi32", use_last_error=True)
_size = ct.c_size_t
_ptr = ct.POINTER

_HANDLE_LIST = 0x00020002
_JOB_LIST = 0x0002000D
_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_LOW_LABEL = "S:(ML;OICI;NW;;;LW)"
_TOKEN_INTEGRITY_LEVEL = 25
_JOB_BASIC_ACCOUNTING_INFORMATION = 1
_JOB_BASIC_PROCESS_ID_LIST = 3
_JOB_EXTENDED_LIMIT_INFORMATION = 9
_JOB_LIMITS = 0x2000 | 0x200 | 0x8  # Kill on close, job memory, active process count.
_MAX_ACTIVE_PROCESSES = 512
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class _BasicLimits(ct.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ct.c_int64), ("PerJobUserTimeLimit", ct.c_int64),
        ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", _size), ("MaximumWorkingSetSize", _size),
        ("ActiveProcessLimit", w.DWORD), ("Affinity", _size),
        ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD),
    ]


class _ExtendedLimits(ct.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits), ("IoInfo", ct.c_uint64 * 6),
        ("ProcessMemoryLimit", _size), ("JobMemoryLimit", _size),
        ("PeakProcessMemoryUsed", _size), ("PeakJobMemoryUsed", _size),
    ]


class _BasicAccounting(ct.Structure):
    _fields_ = [
        ("TotalUserTime", ct.c_int64), ("TotalKernelTime", ct.c_int64),
        ("ThisPeriodTotalUserTime", ct.c_int64), ("ThisPeriodTotalKernelTime", ct.c_int64),
        ("TotalPageFaultCount", w.DWORD), ("TotalProcesses", w.DWORD),
        ("ActiveProcesses", w.DWORD), ("TotalTerminatedProcesses", w.DWORD),
    ]


class _ProcessIdList(ct.Structure):
    _fields_ = [
        ("NumberOfAssignedProcesses", w.DWORD), ("NumberOfProcessIdsInList", w.DWORD),
        ("ProcessIdList", _size * _MAX_ACTIVE_PROCESSES),
    ]


class _StartupInfo(ct.Structure):
    _fields_ = [
        ("cb", w.DWORD), ("lpReserved", w.LPWSTR), ("lpDesktop", w.LPWSTR), ("lpTitle", w.LPWSTR),
        ("dwX", w.DWORD), ("dwY", w.DWORD), ("dwXSize", w.DWORD), ("dwYSize", w.DWORD),
        ("dwXCountChars", w.DWORD), ("dwYCountChars", w.DWORD), ("dwFillAttribute", w.DWORD), ("dwFlags", w.DWORD),
        ("wShowWindow", w.WORD), ("cbReserved2", w.WORD), ("lpReserved2", w.LPVOID),
        ("hStdInput", w.HANDLE), ("hStdOutput", w.HANDLE), ("hStdError", w.HANDLE),
    ]


class _StartupInfoEx(ct.Structure):
    _fields_ = [("StartupInfo", _StartupInfo), ("lpAttributeList", w.LPVOID)]


class _ProcessInfo(ct.Structure):
    _fields_ = [("hProcess", w.HANDLE), ("hThread", w.HANDLE), ("dwProcessId", w.DWORD), ("dwThreadId", w.DWORD)]


class _SecurityAttributes(ct.Structure):
    _fields_ = [("nLength", w.DWORD), ("lpSecurityDescriptor", w.LPVOID), ("bInheritHandle", w.BOOL)]


class _SidAndAttributes(ct.Structure):
    _fields_ = [("Sid", w.LPVOID), ("Attributes", w.DWORD)]


def _api(dll, name, result, *parameters):
    function = getattr(dll, name)
    function.restype = result
    function.argtypes = parameters
    return function


_create_job = _api(_kernel, "CreateJobObjectW", w.HANDLE, w.LPVOID, w.LPCWSTR)
_set_job = _api(_kernel, "SetInformationJobObject", w.BOOL, w.HANDLE, ct.c_int, w.LPVOID, w.DWORD)
_query_job = _api(_kernel, "QueryInformationJobObject", w.BOOL, w.HANDLE, ct.c_int, w.LPVOID, w.DWORD, w.LPVOID)
_terminate_job = _api(_kernel, "TerminateJobObject", w.BOOL, w.HANDLE, w.UINT)
_in_job = _api(_kernel, "IsProcessInJob", w.BOOL, w.HANDLE, w.HANDLE, _ptr(w.BOOL))
_init_attributes = _api(_kernel, "InitializeProcThreadAttributeList", w.BOOL, w.LPVOID, w.DWORD, w.DWORD, _ptr(_size))
_update_attribute = _api(_kernel, "UpdateProcThreadAttribute", w.BOOL, w.LPVOID, w.DWORD,
                         _size, w.LPVOID, _size, w.LPVOID, w.LPVOID)
_free_attributes = _api(_kernel, "DeleteProcThreadAttributeList", None, w.LPVOID)
_create_directory = _api(_kernel, "CreateDirectoryW", w.BOOL, w.LPCWSTR, _ptr(_SecurityAttributes))
_system_directory = _api(_kernel, "GetSystemDirectoryW", w.UINT, w.LPWSTR, w.UINT)
_free_local = _api(_kernel, "LocalFree", w.HLOCAL, w.HLOCAL)
_open_token = _api(_security, "OpenProcessToken", w.BOOL, w.HANDLE, w.DWORD, _ptr(w.HANDLE))
_restrict_token = _api(_security, "CreateRestrictedToken", w.BOOL, w.HANDLE, w.DWORD,
                       w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, _ptr(w.HANDLE))
_set_token = _api(_security, "SetTokenInformation", w.BOOL, w.HANDLE, ct.c_int, w.LPVOID, w.DWORD)
_sid_from_text = _api(_security, "ConvertStringSidToSidW", w.BOOL, w.LPCWSTR, _ptr(w.LPVOID))
_sid_length = _api(_security, "GetLengthSid", w.DWORD, w.LPVOID)
_descriptor = _api(_security, "ConvertStringSecurityDescriptorToSecurityDescriptorW", w.BOOL,
                   w.LPCWSTR, w.DWORD, _ptr(w.LPVOID), w.LPVOID)

_process_args = (w.LPCWSTR, w.LPWSTR, w.LPVOID, w.LPVOID, w.BOOL, w.DWORD, w.LPVOID,
                 w.LPCWSTR, _ptr(_StartupInfoEx), _ptr(_ProcessInfo))
_create_process = _api(_kernel, "CreateProcessW", w.BOOL, *_process_args)
_create_as_user = _api(_security, "CreateProcessAsUserW", w.BOOL, w.HANDLE, *_process_args)


class LowIntegrityUnavailable(OSError):
    """The host cannot provide the additional write boundary."""


def _check(result, *, low_integrity=False):
    if result:
        return result
    error = ct.WinError(ct.get_last_error())
    if low_integrity and error.winerror in {1, 50, 1314}:  # Unsupported by the host or its token privileges.
        raise LowIntegrityUnavailable(str(error)) from error
    raise error


class Job:
    def __init__(self, memory_limit_mb=16384, process_limit=_MAX_ACTIVE_PROCESSES):
        self.handle = _check(_create_job(None, None))
        self._resources = ExitStack()
        self._resources.callback(_winapi.CloseHandle, self.handle)
        self.close = weakref.finalize(self, self._resources.close)
        self._exit_handles = None
        self._stop_task = None
        try:
            limits = _ExtendedLimits()
            limits.BasicLimitInformation.LimitFlags = _JOB_LIMITS
            limits.BasicLimitInformation.ActiveProcessLimit = process_limit
            limits.JobMemoryLimit = memory_limit_mb * 2**20
            _check(_set_job(self.handle, _JOB_EXTENDED_LIMIT_INFORMATION, ct.byref(limits), ct.sizeof(limits)))
        except BaseException:
            self.close()
            raise

    def terminate(self):
        if self.close.alive and self._exit_handles is None:
            members = _ProcessIdList()
            _check(_query_job(self.handle, _JOB_BASIC_PROCESS_ID_LIST, ct.byref(members), ct.sizeof(members), None))
            handles = []
            for pid in members.ProcessIdList[:members.NumberOfProcessIdsInList]:
                try:
                    handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE | _PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                except OSError as error:
                    if error.winerror in {5, 87}:  # Inaccessible or already exited.
                        continue
                    raise
                in_job = w.BOOL()
                if _in_job(handle, self.handle, ct.byref(in_job)) and in_job.value:
                    self._resources.callback(_winapi.CloseHandle, handle)
                    handles.append(handle)
                else:
                    _winapi.CloseHandle(handle)
            _check(_terminate_job(self.handle, 1))
            self._exit_handles = handles

    def _has_live_members(self):
        info = _BasicAccounting()
        _check(_query_job(self.handle, _JOB_BASIC_ACCOUNTING_INFORMATION, ct.byref(info), ct.sizeof(info), None))
        return info.ActiveProcesses or any(
            _winapi.WaitForSingleObject(handle, 0) == _winapi.WAIT_TIMEOUT for handle in self._exit_handles
        )

    def stop(self):
        # Process exit, timeout and cancellation can request cleanup at the same time.
        if self._stop_task is None:
            self._stop_task = asyncio.create_task(self._terminate_and_wait())
        return asyncio.shield(self._stop_task)

    async def _terminate_and_wait(self):
        try:
            self.terminate()
            # Job accounting may hit zero before the member process handles are signaled.
            while self.close.alive and self._has_live_members():
                await asyncio.sleep(0.01)
        finally:
            self.close()


def make_low_directory(path: Path):
    if path.parent.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise OSError("子进程沙箱根目录不是普通目录")
    descriptor = w.LPVOID()
    _check(_descriptor(_LOW_LABEL, 1, ct.byref(descriptor), None))
    try:
        security = _SecurityAttributes(ct.sizeof(_SecurityAttributes), descriptor, False)
        created = _create_directory(str(path), ct.byref(security))
        if not created and ct.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            entry = path.lstat()
            if not stat.S_ISDIR(entry.st_mode) or entry.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise OSError("子进程沙箱目录不是普通目录")
        else:
            _check(created, low_integrity=True)
    finally:
        _free_local(descriptor)


@contextmanager
def _low_token():
    with ExitStack() as stack:
        token = w.HANDLE()
        rights = 0x1 | 0x2 | 0x8 | 0x80 | 0x100  # Assign primary, duplicate, query, adjust default/session.
        _check(_open_token(_winapi.GetCurrentProcess(), rights, ct.byref(token)), low_integrity=True)
        stack.callback(_winapi.CloseHandle, token.value)
        restricted = w.HANDLE()
        # DISABLE_MAX_PRIVILEGE | LUA_TOKEN, then apply a low mandatory integrity label.
        _check(_restrict_token(token, 0x1 | 0x4, 0, None, 0, None, 0, None, ct.byref(restricted)), low_integrity=True)
        stack.callback(_winapi.CloseHandle, restricted.value)
        sid = w.LPVOID()
        _check(_sid_from_text("S-1-16-4096", ct.byref(sid)))
        stack.callback(_free_local, sid)
        label = _SidAndAttributes(sid, 0x20)  # SE_GROUP_INTEGRITY
        _check(_set_token(restricted, _TOKEN_INTEGRITY_LEVEL, ct.byref(label), ct.sizeof(label) + _sid_length(sid)),
               low_integrity=True)
        yield restricted


@contextmanager
def _process_attributes(job, handles):
    # The kernel assigns JOB_LIST during process creation. It also inherits only the selected stdio handles.
    values = [(_JOB_LIST, (w.HANDLE * 1)(job.handle))]
    if handles:
        values.append((_HANDLE_LIST, (w.HANDLE * len(handles))(*handles)))
    size = _size()
    _init_attributes(None, len(values), 0, ct.byref(size))
    buffer = ct.create_string_buffer(size.value)
    _check(_init_attributes(buffer, len(values), 0, ct.byref(size)))
    try:
        for kind, value in values:
            _check(_update_attribute(buffer, 0, kind, ct.byref(value), ct.sizeof(value), None, None))
        yield ct.cast(buffer, w.LPVOID)
    finally:
        _free_attributes(buffer)


class _JobPopenMixin:
    def __init__(self, *args, job, low_integrity=False, **kwargs):
        self._sandbox_job = job
        self._low_integrity = low_integrity
        super().__init__(*args, **kwargs)

    def _execute_child(self, args, executable, preexec_fn, close_fds, pass_fds, cwd, env,
                       startupinfo, creationflags, shell, p2cread, p2cwrite, c2pread, c2pwrite,
                       errread, errwrite, *unused):
        # Keep Popen's handle setup, overlapped pipes, and wait behavior. Replace only CreateProcess.
        try:
            if not isinstance(args, str):
                args = subprocess.list2cmdline(args)
            if shell:
                system_directory = ct.create_unicode_buffer(260)
                length = _check(_system_directory(system_directory, len(system_directory)))
                if length >= len(system_directory):
                    raise OSError("Windows 系统目录路径过长")
                executable = os.path.join(system_directory.value, "cmd.exe")
                args = f'{subprocess.list2cmdline([executable])} /d /s /c "{args}"'
            sys.audit("subprocess.Popen", executable, args, cwd, env)
            startup = _StartupInfoEx()
            startup.StartupInfo.cb = ct.sizeof(startup)
            if shell:
                startup.StartupInfo.dwFlags = _winapi.STARTF_USESHOWWINDOW
                startup.StartupInfo.wShowWindow = _winapi.SW_HIDE
            handles = []
            if -1 not in (p2cread, c2pwrite, errwrite):
                startup.StartupInfo.dwFlags |= _winapi.STARTF_USESTDHANDLES
                startup.StartupInfo.hStdInput = p2cread
                startup.StartupInfo.hStdOutput = c2pwrite
                startup.StartupInfo.hStdError = errwrite
                handles = self._filter_handle_list([int(p2cread), int(c2pwrite), int(errwrite)])
            cmd = ct.create_unicode_buffer(args)
            cwd = os.fsdecode(cwd) if cwd is not None else None
            environment = _environment_block(env) if env is not None else None
            process = _ProcessInfo()
            flags = creationflags | _EXTENDED_STARTUPINFO_PRESENT | _CREATE_UNICODE_ENVIRONMENT
            with ExitStack() as stack:
                startup.lpAttributeList = stack.enter_context(_process_attributes(self._sandbox_job, handles))
                parameters = (executable, cmd, None, None, bool(handles), flags, environment,
                              cwd, ct.byref(startup), ct.byref(process))
                if self._low_integrity:
                    token = stack.enter_context(_low_token())
                    _check(_create_as_user(token, *parameters), low_integrity=True)
                else:
                    _check(_create_process(*parameters))
                _winapi.CloseHandle(process.hThread)
                self._handle = subprocess.Handle(process.hProcess)
                self.pid = process.dwProcessId
                self._child_created = True
        finally:
            self._close_pipe_fds(p2cread, p2cwrite, c2pread, c2pwrite, errread, errwrite)


def _environment_block(env):
    entries = []
    for key, value in sorted(env.items(), key=lambda item: item[0].upper()):
        if not key or "=" in key or "\0" in key or "\0" in value:
            raise ValueError("invalid child environment")
        entries.append(f"{key}={value}")
    return ct.create_unicode_buffer("\0".join(entries) + "\0")


class _Popen(_JobPopenMixin, subprocess.Popen):
    pass


class _OverlappedPopen(_JobPopenMixin, windows_utils.Popen):
    pass


class _JobTransport(windows_events._WindowsSubprocessTransport):
    def _start(self, args, shell, stdin, stdout, stderr, bufsize, *, job, keep_descendants, **kwargs):
        self._proc = _OverlappedPopen(args, shell=shell, stdin=stdin, stdout=stdout, stderr=stderr,
                                      bufsize=bufsize, job=job, **kwargs)

        def job_stopped(done):
            try:
                done.result()
            finally:
                self._process_exited(self._proc.poll())

        def exited(_):
            if keep_descendants:
                self._process_exited(self._proc.poll())
            else:
                job.stop().add_done_callback(job_stopped)

        self._loop._proactor.wait_for_handle(int(self._proc._handle)).add_done_callback(exited)


async def start(args, *, shell=False, low_integrity=False, keep_descendants=False, limit=2**16,
                stdin=None, stdout=None, stderr=None, **kwargs):
    loop = asyncio.get_running_loop()
    if not isinstance(loop, asyncio.ProactorEventLoop):
        raise RuntimeError("Windows 子进程需要 ProactorEventLoop")
    job = Job()
    waiter = loop.create_future()
    protocol = asyncio.subprocess.SubprocessStreamProtocol(limit, loop)
    try:
        transport = _JobTransport(loop, protocol, args[0] if shell else args, shell, stdin, stdout, stderr, 0,
                                  waiter=waiter, extra={"ruojing_job": job}, job=job, low_integrity=low_integrity,
                                  keep_descendants=keep_descendants, **kwargs)
    except BaseException:
        job.close()
        raise
    try:
        await waiter
    except BaseException:
        try:
            await job.stop()
        finally:
            transport.close()
            await transport._wait()
        raise
    return asyncio.subprocess.Process(transport, protocol, loop)


def popen(args, **kwargs):
    job = Job()
    try:
        return _Popen(args, job=job, **kwargs)
    except BaseException:
        job.close()
        raise
