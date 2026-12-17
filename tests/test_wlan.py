"""
Module for testing [nightskycam.location_info.wlan]().
"""

import pytest

from nightskycam.location_info.wlan import (NOT_CONNECTED, WlanError,
                                            _parse_iw, _parse_iwconfig,
                                            get_wlan_info, get_wlan_interfaces)

# 'iw dev wlan0 link', newer systems
_IW_CONNECTED = """Connected to 11:22:33:44:55:66 (on wlan0)
\tSSID: my-network
\tfreq: 2437
\tRX: 1234567 bytes (8901 packets)
\tTX: 234567 bytes (2345 packets)
\tsignal: -47 dBm
\ttx bitrate: 72.2 MBit/s MCS 7 short GI
"""

_IW_NOT_CONNECTED = "Not connected.\n"

# 'iwconfig wlan0', older systems
_IWCONFIG_CONNECTED = """wlan0     IEEE 802.11  ESSID:"my-network"
          Mode:Managed  Frequency:2.437 GHz  Access Point: 11:22:33:44:55:66
          Bit Rate=72.2 Mb/s   Tx-Power=31 dBm
          Retry short limit:7   RTS thr:off   Fragment thr:off
          Power Management:on
          Link Quality=63/70  Signal level=-47 dBm
          Rx invalid nwid:0  Rx invalid crypt:0  Rx invalid frag:0
"""

_IWCONFIG_NOT_CONNECTED = """wlan0     IEEE 802.11  ESSID:off/any
          Mode:Managed  Access Point: Not-Associated   Tx-Power=31 dBm
          Retry short limit:7   RTS thr:off   Fragment thr:off
          Power Management:on
"""

# older drivers report the signal as a quality ratio
_IWCONFIG_RATIO = """wlan0     IEEE 802.11bg  ESSID:"my-network"
          Mode:Managed  Frequency:2.437 GHz  Access Point: 11:22:33:44:55:66
          Bit Rate:54 Mb/s   Tx-Power:20 dBm   Sensitivity=0/0
          Link Quality:5/5  Signal level:40/100  Noise level:0/100
"""

_IWCONFIG_NO_WIRELESS = "eth0      no wireless extensions.\n"


def test_parse_iw_connected() -> None:
    """
    Information is read from the output of 'iw'.
    """
    info = _parse_iw("wlan0", _IW_CONNECTED)
    assert info.connected
    assert info.interface == "wlan0"
    assert info.ssid == "my-network"
    assert info.signal == "-47 dBm"
    assert info.bitrate == "72.2 Mb/s"
    assert "my-network" in str(info)


def test_parse_iwconfig_connected() -> None:
    """
    The output of 'iwconfig' is read to the same values
    as the output of 'iw'.
    """
    info = _parse_iwconfig("wlan0", _IWCONFIG_CONNECTED)
    assert info == _parse_iw("wlan0", _IW_CONNECTED)


@pytest.mark.parametrize(
    "parser,output",
    (
        (_parse_iw, _IW_NOT_CONNECTED),
        (_parse_iwconfig, _IWCONFIG_NOT_CONNECTED),
    ),
)
def test_parse_not_connected(parser, output: str) -> None:
    """
    A non associated interface is reported as not connected,
    and not as an error.
    """
    info = parser("wlan0", output)
    assert not info.connected
    assert info.ssid == NOT_CONNECTED
    assert str(info) == "not connected"


def test_parse_iwconfig_signal_ratio() -> None:
    """
    Drivers reporting the signal as a ratio are supported.
    """
    info = _parse_iwconfig("wlan0", _IWCONFIG_RATIO)
    assert info.ssid == "my-network"
    assert info.signal == "40/100"
    assert info.bitrate == "54 Mb/s"


@pytest.mark.parametrize(
    "parser,output",
    (
        (_parse_iw, "command failed: No such device (-19)\n"),
        (_parse_iwconfig, _IWCONFIG_NO_WIRELESS),
        (_parse_iwconfig, ""),
    ),
)
def test_parse_unsupported(parser, output: str) -> None:
    """
    An output that does not hold wlan information results
    in an error, and not in a (wrong) 'not connected' report.
    """
    with pytest.raises(WlanError):
        parser("wlan0", output)


def test_unknown_interface() -> None:
    """
    Requesting an interface that does not exist results in an error.
    """
    with pytest.raises(WlanError):
        get_wlan_info("nosuchinterface0")


def test_system() -> None:
    """
    Reading the wlan information of the host does not
    raise, whether or not it has a wireless interface
    (requires 'iw' or 'iwconfig' to be installed if it has one).
    """
    interfaces = get_wlan_interfaces()
    info = get_wlan_info()
    if not interfaces:
        assert info is None
    else:
        assert info is not None
        assert info.interface in interfaces
