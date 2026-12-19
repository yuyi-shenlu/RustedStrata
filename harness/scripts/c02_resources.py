"""Windows Job Object limits for an owned experiment worker and all descendants."""
import ctypes
from ctypes import wintypes as w
import os

_job = None


def apply_limits(cpu_percent, memory_mb):
    global _job
    if os.name != 'nt':
        raise RuntimeError('resource_limits_currently_windows_only')

    class IO(ctypes.Structure):
        _fields_ = [(k, ctypes.c_ulonglong) for k in ['ReadOperationCount', 'WriteOperationCount', 'OtherOperationCount',
                    'ReadTransferCount', 'WriteTransferCount', 'OtherTransferCount']]

    class BASIC(ctypes.Structure):
        _fields_ = [('PerProcessUserTimeLimit', ctypes.c_longlong), ('PerJobUserTimeLimit', ctypes.c_longlong),
                    ('LimitFlags', w.DWORD), ('MinimumWorkingSetSize', ctypes.c_size_t),
                    ('MaximumWorkingSetSize', ctypes.c_size_t), ('ActiveProcessLimit', w.DWORD),
                    ('Affinity', ctypes.c_size_t), ('PriorityClass', w.DWORD), ('SchedulingClass', w.DWORD)]

    class EXTENDED(ctypes.Structure):
        _fields_ = [('BasicLimitInformation', BASIC), ('IoInfo', IO), ('ProcessMemoryLimit', ctypes.c_size_t),
                    ('JobMemoryLimit', ctypes.c_size_t), ('PeakProcessMemoryUsed', ctypes.c_size_t), ('PeakJobMemoryUsed', ctypes.c_size_t)]

    class CPU(ctypes.Structure):
        _fields_ = [('ControlFlags', w.DWORD), ('CpuRate', w.DWORD)]

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.GetCurrentProcess.restype = w.HANDLE
    kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    kernel.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    kernel.QueryInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.c_void_p]
    _job = kernel.CreateJobObjectW(None, None)
    if not _job:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = EXTENDED()
    # 退出时清理所属进程。
    limits.BasicLimitInformation.LimitFlags = 0x2000 | 0x200
    limits.JobMemoryLimit = int(memory_mb * 1024**2)
    cpu = CPU(0x1 | 0x4, int(cpu_percent * 100))
    for cls, data in [(9, limits), (15, cpu)]:
        if not kernel.SetInformationJobObject(_job, cls, ctypes.byref(data), ctypes.sizeof(data)):
            raise ctypes.WinError(ctypes.get_last_error())
    if not kernel.AssignProcessToJobObject(_job, kernel.GetCurrentProcess()):
        raise ctypes.WinError(ctypes.get_last_error())
    def measured():
        actual = EXTENDED()
        if not kernel.QueryInformationJobObject(_job, 9, ctypes.byref(actual), ctypes.sizeof(actual), None):
            raise ctypes.WinError(ctypes.get_last_error())
        return {'jobMemoryLimitBytes': actual.JobMemoryLimit, 'peakJobMemoryBytes': actual.PeakJobMemoryUsed,
                'cpuHardCapPercentOfMachine': cpu_percent, 'jobLimitFlags': actual.BasicLimitInformation.LimitFlags}
    return measured
