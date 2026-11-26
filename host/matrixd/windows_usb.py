"""The USB product string of a device on Windows.

pyserial's Windows backend leaves `product` unset. Windows keeps the string a
device reported as the "bus reported device description" of its device node.
"""

import ctypes
import sys
import uuid

_CR_SUCCESS = 0
_DEVPROP_TYPE_STRING = 0x12


class _DevPropKey(ctypes.Structure):
    _fields_ = [("fmtid", ctypes.c_ubyte * 16), ("pid", ctypes.c_uint32)]


# DEVPKEY_Device_BusReportedDeviceDesc
_BUS_REPORTED_DESC = _DevPropKey(
    (ctypes.c_ubyte * 16)(*uuid.UUID("540b947e-8b40-45bc-a8a2-6a0b894cbda2").bytes_le),
    4,
)


def bus_reported_product(instance_id: str, cfgmgr=None) -> str | None:
    """The product string of the present device `instance_id`, or None.

    `cfgmgr` is the cfgmgr32 library; None loads it, on Windows only.
    """
    if cfgmgr is None:
        if sys.platform != "win32":
            return None
        cfgmgr = ctypes.windll.cfgmgr32  # Loads the DLL once.
    devinst = ctypes.c_uint32()
    if cfgmgr.CM_Locate_DevNodeW(ctypes.byref(devinst), instance_id, 0) != _CR_SUCCESS:
        return None
    type_ = ctypes.c_uint32()
    buffer = ctypes.create_unicode_buffer(256)
    size = ctypes.c_uint32(ctypes.sizeof(buffer))
    result = cfgmgr.CM_Get_DevNode_PropertyW(
        devinst,
        ctypes.byref(_BUS_REPORTED_DESC),
        ctypes.byref(type_),
        buffer,
        ctypes.byref(size),
        0,
    )
    if result != _CR_SUCCESS or type_.value != _DEVPROP_TYPE_STRING:
        return None
    return buffer.value
