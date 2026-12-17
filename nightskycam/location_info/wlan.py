"""
Module for reading WLAN connection information.

Two generations of wireless tooling are supported:

- ``iw`` (nl80211), the current stack, available on newer systems.
- ``iwconfig`` (wireless extensions), the legacy stack, available on
  older systems.

Whichever is installed and answers for the interface is used.
"""

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

NOT_CONNECTED = "Not connected"
"""Value of [WlanInfo.ssid]() when the interface is not associated."""

_NOT_AVAILABLE = "N/A"

_SYS_CLASS_NET = Path("/sys/class/net")
_PROC_NET_WIRELESS = Path("/proc/net/wireless")

_TIMEOUT = 5.0
"""Max duration (seconds) of a call to 'iw' / 'iwconfig'."""


class WlanError(Exception):
    """
    Raised when a wireless interface exists, but its
    status could not be read.
    """


@dataclass
class WlanInfo:
    """Dataclass containing WLAN connection information"""

    interface: str
    ssid: str
    signal: str
    bitrate: str

    @property
    def connected(self) -> bool:
        return self.ssid != NOT_CONNECTED

    def __str__(self) -> str:
        if not self.connected:
            return "not connected"
        return f"ssid={self.ssid}, signal={self.signal}, bitrate={self.bitrate}"


def get_wlan_interfaces() -> List[str]:
    """
    List the wireless interfaces of the system, e.g. ['wlan0'].

    Interfaces are detected via sysfs, which covers both the
    nl80211 drivers (they expose 'phy80211') and the older
    wireless extensions drivers (they expose 'wireless').
    '/proc/net/wireless' is used as a fallback.

    Returns:
        The names of the wireless interfaces, sorted. Empty list
        if the system has no wireless interface.
    """
    interfaces: List[str] = []
    try:
        entries = sorted(_SYS_CLASS_NET.iterdir())
    except OSError:
        entries = []
    for entry in entries:
        if (entry / "phy80211").exists() or (entry / "wireless").exists():
            interfaces.append(entry.name)
    if interfaces:
        return interfaces
    # fallback for systems on which sysfs is not
    # mounted or does not expose the information above
    try:
        lines = _PROC_NET_WIRELESS.read_text().splitlines()
    except OSError:
        return []
    for line in lines:
        match = re.match(r"\s*([^:\s]+):", line)
        if match:
            interfaces.append(match.group(1))
    return sorted(interfaces)


def _run(command: List[str]) -> str:
    """
    Run the command and return its output (stdout and stderr
    concatenated, as 'iwconfig' writes part of its information
    to stderr).

    Raises:
        WlanError: if the command is not installed, timed out
            or exited with an error.
    """
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, check=True, timeout=_TIMEOUT
        )
    except FileNotFoundError as e:
        raise WlanError(f"'{command[0]}' is not installed") from e
    except subprocess.TimeoutExpired as e:
        raise WlanError(f"'{' '.join(command)}' timed out") from e
    except subprocess.CalledProcessError as e:
        details = (e.stderr or e.stdout or "").strip().replace("\n", " ")
        raise WlanError(
            f"'{' '.join(command)}' exited with {e.returncode}"
            f"{': ' + details if details else ''}"
        ) from e
    return f"{result.stdout}\n{result.stderr}"


def _bitrate(value: str, unit: str) -> str:
    """
    Normalize a bit rate, so that it reads the same
    whichever tool reported it, e.g. '72.2 Mb/s'.
    """
    prefix = unit[0].upper() if unit and unit[0].upper() in ("K", "M", "G") else ""
    return f"{value} {prefix}b/s"


def _parse_iw(interface: str, output: str) -> WlanInfo:
    """
    Parse the output of 'iw dev <interface> link'.

    Raises:
        WlanError: if the output can not be understood.
    """
    not_connected = WlanInfo(interface, NOT_CONNECTED, _NOT_AVAILABLE, _NOT_AVAILABLE)
    if re.search(r"^\s*Not connected", output, re.MULTILINE):
        return not_connected
    if not re.search(r"^\s*Connected to", output, re.MULTILINE):
        raise WlanError(f"failed to parse the output of 'iw dev {interface} link'")

    ssid_match = re.search(r"^\s*SSID:\s*(.+?)\s*$", output, re.MULTILINE)
    if ssid_match is None or not ssid_match.group(1):
        return not_connected
    ssid = ssid_match.group(1)

    signal_match = re.search(r"signal:\s*(-?\d+)\s*dBm", output)
    signal = f"{signal_match.group(1)} dBm" if signal_match else _NOT_AVAILABLE

    bitrate_match = re.search(
        r"tx bitrate:\s*(\d+\.?\d*)\s*([KMG]?)bit/s", output, re.IGNORECASE
    )
    bitrate = (
        _bitrate(bitrate_match.group(1), bitrate_match.group(2))
        if bitrate_match
        else _NOT_AVAILABLE
    )

    return WlanInfo(interface=interface, ssid=ssid, signal=signal, bitrate=bitrate)


def _parse_iwconfig(interface: str, output: str) -> WlanInfo:
    """
    Parse the output of 'iwconfig <interface>'.

    Raises:
        WlanError: if the interface does not support wireless
            extensions, or if the output can not be understood.
    """
    if "no wireless extensions" in output:
        raise WlanError(f"{interface} does not support wireless extensions")
    if "ESSID" not in output:
        raise WlanError(f"failed to parse the output of 'iwconfig {interface}'")

    # not associated: iwconfig reports ESSID:off/any (i.e. unquoted)
    ssid_match = re.search(r'ESSID:"([^"]*)"', output)
    if ssid_match is None or not ssid_match.group(1):
        return WlanInfo(interface, NOT_CONNECTED, _NOT_AVAILABLE, _NOT_AVAILABLE)
    ssid = ssid_match.group(1)

    # signal is reported either in dBm, or as a quality ratio
    signal_match = re.search(r"Signal level[=:]\s*(-?\d+)\s*dBm", output)
    if signal_match:
        signal = f"{signal_match.group(1)} dBm"
    else:
        signal_match = re.search(r"Signal level[=:]\s*(\d+)/(\d+)", output)
        if signal_match:
            signal = f"{signal_match.group(1)}/{signal_match.group(2)}"
        else:
            signal = _NOT_AVAILABLE

    bitrate_match = re.search(r"Bit Rate[=:]\s*(\d+\.?\d*)\s*([KMG]?)b/s", output)
    bitrate = (
        _bitrate(bitrate_match.group(1), bitrate_match.group(2))
        if bitrate_match
        else _NOT_AVAILABLE
    )

    return WlanInfo(interface=interface, ssid=ssid, signal=signal, bitrate=bitrate)


def _get_interface_info(interface: str) -> WlanInfo:
    """
    Read the status of the interface, using 'iw' if it can
    answer, 'iwconfig' otherwise.

    Raises:
        WlanError: if no tool could report the status of
            the interface.
    """
    backends = (
        (["iw", "dev", interface, "link"], _parse_iw),
        (["iwconfig", interface], _parse_iwconfig),
    )
    errors: List[str] = []
    for command, parser in backends:
        try:
            return parser(interface, _run(command))
        except WlanError as e:
            errors.append(str(e))
    raise WlanError(f"failed to read the status of {interface}: {'; '.join(errors)}")


def get_wlan_info(interface: Optional[str] = None) -> Optional[WlanInfo]:
    """
    Get WLAN connection information, using 'iw' (newer systems)
    or 'iwconfig' (older systems).

    Args:
        interface: Wireless interface name (e.g. 'wlan0').
            If None, the wireless interfaces of the system are
            auto-detected, and the first connected one is reported
            (the first one, if none is connected).

    Returns:
        WlanInfo object containing connection details, or None if the
        system has no wireless interface. If an interface was found but
        is not associated to an access point, an instance with
        [NOT_CONNECTED]() as ssid is returned.

    Raises:
        WlanError: if a wireless interface exists, but none of the
            supported tools could report its status (e.g. neither
            'iw' nor 'iwconfig' is installed).
    """
    if interface is not None:
        return _get_interface_info(interface)

    interfaces = get_wlan_interfaces()
    if not interfaces:
        return None

    info: Optional[WlanInfo] = None
    errors: List[str] = []
    for interface_ in interfaces:
        try:
            info_ = _get_interface_info(interface_)
        except WlanError as e:
            errors.append(str(e))
            continue
        if info_.connected:
            return info_
        if info is None:
            info = info_
    if info is None:
        raise WlanError("; ".join(errors))
    return info
