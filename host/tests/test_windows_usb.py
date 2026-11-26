"""pyserial leaves `product` unset on Windows; it comes from the device node."""

import pytest
from matrixd import transport, windows_usb
from matrixd.__main__ import main
from matrixd.transport import find_port

# Windows instance ID of the USB device behind a port -> its product string.
PRODUCTS = {
    "USB\\VID_2E8A&PID_000C\\PROBE1": "Debug Probe (CMSIS-DAP)",
    "USB\\VID_2E8A&PID_0009\\PICO1": "Pico 2",
    "USB\\VID_2E8A&PID_0009\\MATRIX1": "matrix_fw",
}


@pytest.fixture
def windows_ports(make_port_info, monkeypatch):
    monkeypatch.setattr(transport, "bus_reported_product", PRODUCTS.get)

    def port(device, serial_number, pid=0x0009, vid=0x2E8A):
        return make_port_info(
            device, vid=vid, pid=pid, product=None, serial_number=serial_number
        )

    return [
        port("COM3", "PROBE1", pid=0x000C),
        port("COM4", "PICO1"),
        port("COM5", "MATRIX1", vid=0x1234),
        port("COM6", None),
        port("COM7", "MATRIX1"),
    ]


def test_auto_finds_the_board_without_a_pyserial_product(windows_ports):
    assert find_port(list_ports=lambda: windows_ports) == "COM7"
    assert find_port(list_ports=lambda: windows_ports[:-1]) is None


def test_list_ports_shows_and_marks_the_board(windows_ports, capsys):
    assert main(["list-ports"], list_ports=lambda: windows_ports) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "Debug Probe" in lines[0] and "Pico 2" in lines[1]
    assert "matrix_fw" in lines[4] and "<- matrix" in lines[4]
    assert sum("<- matrix" in line for line in lines) == 1


class FakeCfgMgr:
    """The two cfgmgr32 calls, for a single present device."""

    def __init__(self, instance_id, product, property_type=0x12):
        self.instance_id = instance_id
        self.product = product
        self.property_type = property_type

    def CM_Locate_DevNodeW(self, devinst, instance_id, flags):
        if instance_id != self.instance_id:
            return 0x0D  # CR_NO_SUCH_DEVNODE
        devinst._obj.value = 7
        return 0

    def CM_Get_DevNode_PropertyW(self, devinst, key, type_, buffer, size, flags):
        # DEVPKEY_Device_BusReportedDeviceDesc
        assert devinst.value == 7 and key._obj.pid == 4
        assert bytes(key._obj.fmtid)[:4] == bytes.fromhex("7e940b54")
        type_._obj.value = self.property_type
        buffer.value = self.product
        return 0


def test_bus_reported_product_reads_the_device_node():
    cfgmgr = FakeCfgMgr("USB\\X", "matrix_fw")
    assert windows_usb.bus_reported_product("USB\\X", cfgmgr) == "matrix_fw"


def test_bus_reported_product_is_none_for_a_missing_device_or_property():
    assert windows_usb.bus_reported_product("USB\\Y", FakeCfgMgr("USB\\X", "a")) is None
    not_a_string = FakeCfgMgr("USB\\X", "a", property_type=0x07)
    assert windows_usb.bus_reported_product("USB\\X", not_a_string) is None


def test_bus_reported_product_is_none_off_windows(monkeypatch):
    monkeypatch.setattr(windows_usb.sys, "platform", "darwin")
    assert windows_usb.bus_reported_product("USB\\X") is None
