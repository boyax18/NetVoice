"""Read-only IPv4 adapter inventory for the server console."""

from __future__ import annotations

import ctypes as c
import socket
import sys
from dataclasses import dataclass
from ipaddress import IPv4Address

IF_TYPE_ETHERNET_CSMACD = 6
IF_TYPE_SOFTWARE_LOOPBACK = 24
IF_TYPE_IEEE80211 = 71
IF_OPER_STATUS_UP = 1
HARDWARE_INTERFACE = 1  # First bit of MIB_IF_ROW2.InterfaceAndOperStatusFlags.
IP_DAD_STATE_PREFERRED = 4
ERROR_NOT_FOUND = 1168


@dataclass(frozen=True, order=True)
class AdapterAddress:
    kind: str
    name: str
    address: IPv4Address

    @property
    def phone_candidate(self) -> bool:
        return self.kind in ("Wi-Fi", "Ethernet") and not self.address.is_link_local


def local_ipv4_addresses() -> set[AdapterAddress]:
    if sys.platform == "win32":
        return _windows_ipv4_addresses()
    # Keep the portable startup hint, without inferring hardware from a hostname lookup.
    infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET, socket.SOCK_STREAM)
    return {
        AdapterAddress("Unclassified", "", address)
        for info in infos
        if not (address := IPv4Address(info[4][0])).is_loopback and not address.is_unspecified
    }


class _InterfaceRow(c.Structure):
    # Windows SDK MIB_IF_ROW2 layout. The unused trailing counters are all ULONG64.
    _fields_ = [
        ("luid", c.c_uint64), ("index", c.c_uint32), ("guid", c.c_uint32 * 4),
        ("alias", c.c_wchar * 257), ("description", c.c_wchar * 257),
        ("physical_address_length", c.c_uint32), ("physical_address", c.c_ubyte * 32),
        ("permanent_address", c.c_ubyte * 32), ("mtu", c.c_uint32),
        ("if_type", c.c_uint32), ("tunnel_type", c.c_uint32), ("media_type", c.c_uint32),
        ("physical_medium_type", c.c_uint32), ("access_type", c.c_uint32),
        ("direction_type", c.c_uint32), ("flags", c.c_ubyte), ("oper_status", c.c_uint32),
        ("admin_status", c.c_uint32), ("media_connect_state", c.c_uint32),
        ("network_guid", c.c_uint32 * 4), ("connection_type", c.c_uint32),
        ("counters", c.c_uint64 * 20),
    ]


class _UnicastRow(c.Structure):
    # SOCKADDR_INET is a 28-byte union. The IPv4 sin_addr starts at byte 4.
    _fields_ = [
        ("sockaddr", c.c_ubyte * 28), ("luid", c.c_uint64), ("index", c.c_uint32),
        ("prefix_origin", c.c_uint32), ("suffix_origin", c.c_uint32),
        ("valid_lifetime", c.c_uint32), ("preferred_lifetime", c.c_uint32),
        ("prefix_length", c.c_ubyte), ("skip_as_source", c.c_ubyte), ("dad_state", c.c_uint32),
        ("scope_id", c.c_uint32), ("created", c.c_int64),
    ]


def _table_rows(api, read_table, row_type, *args):
    class Table(c.Structure):
        _fields_ = [("count", c.c_uint32), ("first_row", row_type)]

    pointer = c.POINTER(Table)()
    status = read_table(*args, c.byref(pointer))
    if status == ERROR_NOT_FOUND:
        return []
    if status:
        raise c.WinError(status)
    try:
        rows = (row_type * pointer.contents.count).from_address(c.addressof(pointer.contents.first_row))
        return [row_type.from_buffer_copy(row) for row in rows]
    finally:
        api.FreeMibTable(pointer)


def _windows_ipv4_addresses() -> set[AdapterAddress]:
    api = c.windll.iphlpapi
    interfaces = _table_rows(api, api.GetIfTable2, _InterfaceRow)
    addresses = _table_rows(api, api.GetUnicastIpAddressTable, _UnicastRow, c.c_ushort(socket.AF_INET))
    return _windows_snapshot(interfaces, addresses)


def _windows_snapshot(interfaces, addresses) -> set[AdapterAddress]:
    active = {row.luid: row for row in interfaces
              if row.oper_status == IF_OPER_STATUS_UP and row.if_type != IF_TYPE_SOFTWARE_LOOPBACK}
    result = set()
    for entry in addresses:
        row = active.get(entry.luid)
        if row is None or entry.dad_state != IP_DAD_STATE_PREFERRED or entry.skip_as_source:
            continue
        address = IPv4Address(bytes(entry.sockaddr[4:8]))
        if address.is_loopback or address.is_unspecified:
            continue
        if not row.flags & HARDWARE_INTERFACE:
            kind = "Virtual/software"
        else:
            kind = {IF_TYPE_IEEE80211: "Wi-Fi", IF_TYPE_ETHERNET_CSMACD: "Ethernet"}.get(row.if_type, "Other hardware")
        result.add(AdapterAddress(kind, row.alias, address))
    return result
