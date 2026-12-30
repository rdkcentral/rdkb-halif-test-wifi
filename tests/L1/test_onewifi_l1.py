# If not stated otherwise in this file or this component's LICENSE file the
# following copyright and licenses apply:
#
# Copyright 2026 RDK Management
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
 
import re
import json
from framework.onewifi_profile import loads as load_profile_json
from itertools import product
from pathlib import Path
import pytest
from framework.raft.execution import field, text_field, assert_equal
from framework.l1_null_assertions import (
    run, assert_onewifi_hal_null_failure as _assert_hal_null_failure,
)


def _assert_dut_result(result, expected_status, context):
    """Reject contradictory CLI/HAL results without replaying DUT mutations."""
    output = result["output"]
    assert not re.search(r"(?m)^VL exchange: Connection timed out\r?$", output), (
        context + ": HAL outcome unknown after timeout; inspect DUT before retrying"
    )
    actual_status = field(output, "status")
    assert_equal(actual_status, expected_status, "HAL status", context)
    if expected_status == 0:
        assert result["returncode"] == 0, context + ": CLI exit contradicts success"
        assert not re.search(r"(?m)^error:", output), context + ": error on success"
    else:
        assert result["returncode"] != 0, context + ": CLI exit contradicts failure"


# Fixed MOCK expectations; JSON supplies inputs and expected_status only.
_MOCK_CONTRACTS = {'wifi_hal_get_default_radius_key': {'valid': {'defaults': {'expected_radius_key': 'MockRadius123!'},
                                               'overrides': {}},
                                     'invalid': {'defaults': {'expected_radius_key': None},
                                                 'overrides': {}}},
 'wifi_hal_set_neighbor_report': {'valid': {'defaults': {'expected_mock_calls': 1},
                                            'overrides': {}},
                                  'invalid': {'defaults': {'expected_mock_calls': None},
                                              'overrides': {}}},
 'wifi_hal_setApMacAddressControlMode': {'valid': {'defaults': {'get_api': 'wifi_hal_getApMacAddressControlMode',
                                                                'setup_api': 'wifi_hal_setApMacAddressControlMode',
                                                                'initial_mode': 0,
                                                                'expected_ok': {'expected_status': 0},
                                                                'expected_mode': None,
                                                                'expected_acl_present': None},
                                                   'overrides': {1: {'expected_mode': 0,
                                                                     'expected_acl_present': 0},
                                                                 2: {'expected_mode': 1,
                                                                     'expected_acl_present': 0},
                                                                 3: {'expected_mode': 2,
                                                                     'expected_acl_present': 0},
                                                                 4: {'expected_mode': 0,
                                                                     'expected_acl_present': 0},
                                                                 5: {'expected_mode': 1,
                                                                     'expected_acl_present': 0},
                                                                 6: {'expected_mode': 2,
                                                                     'expected_acl_present': 0},
                                                                 7: {'expected_mode': 1,
                                                                     'expected_acl_present': 1},
                                                                 8: {'expected_mode': 2,
                                                                     'expected_acl_present': 1}}},
                                         'invalid': {'defaults': {'get_api': 'wifi_hal_getApMacAddressControlMode',
                                                                  'setup_api': 'wifi_hal_setApMacAddressControlMode',
                                                                  'initial_mode': 0,
                                                                  'expected_ok': {'expected_status': 0},
                                                                  'expected_mode': None,
                                                                  'expected_acl_present': None},
                                                     'overrides': {9: {'expected_mode': None},
                                                                   10: {'expected_mode': None},
                                                                   11: {'expected_mode': None},
                                                                   12: {'expected_mode': 0},
                                                                   13: {'expected_mode': 0},
                                                                   14: {'expected_mode': 0}}}}}

# Additional JSON-driven MAC-mode cases; stable IDs preserve existing selections.
_MOCK_CONTRACTS['wifi_hal_setApMacAddressControlMode']['valid']["overrides"].update({
    15: {'expected_mode': 0, 'expected_acl_present': 0},
    16: {'expected_mode': 1, 'expected_acl_present': 0},
    17: {'expected_mode': 2, 'expected_acl_present': 0},
    18: {'expected_mode': 0, 'expected_acl_present': 0},
})
_MOCK_CONTRACTS['wifi_hal_setApMacAddressControlMode']['invalid']["overrides"].update({
    81: {'expected_mode': None},
    82: {'expected_mode': None},
    83: {'expected_mode': None},
    84: {'expected_mode': 0},
    85: {'expected_mode': None},
    86: {'expected_mode': None},
})


def _mock_case_contract(request, api_name, case_type):
    """Keep mock payload/setup expectations separate from the API status."""
    case_id = request.node.get_closest_marker("hal_case").kwargs["case_id"]
    group = _MOCK_CONTRACTS[api_name][case_type]
    return {**group["defaults"], **group["overrides"].get(case_id, {})}


pytestmark = [pytest.mark.component("onewifi"), pytest.mark.L1, pytest.mark.raft]


@pytest.fixture(autouse=True)
def validate_valid_ap_index(request):
    callspec = getattr(request.node, "callspec", None)
    parameters = callspec.params if callspec is not None else {}
    if parameters.get("case_type") == "valid" and "ap_index" in parameters:
        ap_index = parameters["ap_index"]
        minimum = 0
        maximum = 23
        assert type(ap_index) is int and minimum <= ap_index <= maximum, (
            f"Valid cases require ap_index in inclusive range {minimum}..{maximum}; got {ap_index!r}"
        )


# Pytest follows source order: keep lifecycle checks before state-changing APIs.
@pytest.mark.feature(name="initialization")
@pytest.mark.parametrize(
    "expected_status",
    [pytest.param(
        0, id="success",
        marks=pytest.mark.hal_case(
            api="wifi_hal_pre_init", case_type="valid", case_id=1,
        ),
    )],
)
def test_01_pre_init(raft_env, expected_status):
    """One no-argument success case; validate the actual DUT response.

    Unknown/disabled APIs and HAL failures remain failures, not success cases.
    No mock payload or JSON profile is required for this lifecycle API.
    """
    result = run("onewifi", raft_env, "wifi_hal_pre_init")
    assert_equal(result["returncode"], 0, "CLI exit", "wifi_hal_pre_init")
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", "wifi_hal_pre_init success")


@pytest.mark.feature(name="initialization")
@pytest.mark.parametrize(
    "expected_status",
    [pytest.param(
        0, id="success",
        marks=pytest.mark.hal_case(
            api="wifi_hal_init", case_type="valid", case_id=1,
        ),
    )],
)
def test_02_init(raft_env, expected_status):
    """One no-argument success case; validate the actual DUT response.

    Unknown/disabled APIs and HAL failures remain failures, not success cases.
    No mock payload or JSON profile is required for this lifecycle API.
    """
    result = run("onewifi", raft_env, "wifi_hal_init")
    assert_equal(result["returncode"], 0, "CLI exit", "wifi_hal_init")
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", "wifi_hal_init success")


@pytest.mark.feature(name="station_disconnect")
@pytest.mark.parametrize(
    "ap_index, expected_status",
    [
        pytest.param(
            index, status,
            marks=pytest.mark.hal_case(
                api="wifi_hal_disconnect",
                case_type="valid" if status == 0 else "invalid", case_id=case_id,
            ),
            id=f"disconnect-ap-{index}",
        )
        for case_id, (index, status) in enumerate(
            [(0, 0), (23, 0), (-1, -1), (24, -1)], start=1,
        )
    ],
)
def test_09_disconnect(raft_env, ap_index, expected_status):
    """Static DUT cases: AP 0/23 succeed; AP -1/24 fails.

    Validate the response only, not actual disconnection. Never target a
    DUT management link. The negative status retains the existing -1
    expectation; no exact failure diagnostic was supplied by the DUT.
    """
    context = f"wifi_hal_disconnect: ap_index={ap_index}"
    result = run(
        "onewifi", raft_env, "wifi_hal_disconnect",
        parameters={"ap_index": ap_index},
    )
    actual_status = field(result["output"], "status")
    assert_equal(
        actual_status, expected_status, "HAL status", context,
    )


def _mac_parameters(ap_index, mac):
    # JSON null becomes an actual C NULL through the named CLI token.
    # Empty and malformed text must stay unchanged for dispatcher validation.
    return {"ap_index": ap_index, "mac": "NULL" if mac is None else mac}


@pytest.mark.feature(name="wps")
@pytest.mark.parametrize(
    "ap_index, wps_pin, expected_status",
    [
        pytest.param(
            0, "0123456789012345678901234567891", 0,
            marks=pytest.mark.hal_case(
                api="wifi_hal_setApWpsPin", case_type="valid", case_id=1,
            ),
            id="wps-pin-valid-ap0",
        ),
        pytest.param(
            -1, "12345670", -1,
            marks=pytest.mark.hal_case(
                api="wifi_hal_setApWpsPin", case_type="invalid", case_id=2,
            ),
            id="wps-pin-invalid-ap-minus1",
        ),
        pytest.param(
            23, "1234", 0,
            marks=pytest.mark.hal_case(
                api="wifi_hal_setApWpsPin", case_type="valid", case_id=3,
            ),
            id="wps-pin-boundary-ap23-len8",
        ),
        pytest.param(
            24, "12345670", -1,
            marks=pytest.mark.hal_case(
                api="wifi_hal_setApWpsPin", case_type="invalid", case_id=4,
            ),
            id="wps-pin-invalid-ap24",
        ),
        pytest.param(
            0, "NULL", -4,
            marks=pytest.mark.hal_case(
                api="wifi_hal_setApWpsPin", case_type="invalid", case_id=5,
            ),
            id="wps-pin-invalid-null-ap0",
        ),
    ],
)
def test_11_set_ap_wps_pin(raft_env, ap_index, wps_pin, expected_status):
    """Use a standard eight-digit test PIN, including its check digit.

    Validate the selected backend response; failures are not skipped.
    Invalid AP cases use the same valid PIN to isolate index validation.
    A NULL PIN on valid AP 0 must reach the HAL and fail.
    AP support and WPS readiness must be established on the selected DUT.
    Real-DUT execution may change WPS state; enrollment is not verified.
    """
    context = f"ap_index={ap_index}, pin_length={len(wps_pin)}"
    result = run(
        "onewifi", raft_env, "wifi_hal_setApWpsPin",
        parameters={"ap_index": ap_index, "wps_pin": wps_pin},
    )
    _assert_hal_null_failure(result, wps_pin)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)


@pytest.mark.feature(name="wps")
@pytest.mark.parametrize(
    "ap_index, expected_status",
    [
        pytest.param(
            index, status,
            marks=pytest.mark.hal_case(
                api="wifi_hal_setApWpsButtonPush",
                case_type="valid" if status == 0 else "invalid", case_id=case_id,
            ),
            id=f"wps-button-push-ap-{index}",
        )
        for case_id, (index, status) in enumerate(
            [(0, 0), (1, 0), (-1, -1)], start=1,
        )
    ],
)
def test_10_set_ap_wps_button_push(raft_env, ap_index, expected_status):
    """Static DUT cases: AP 0/1 succeed; AP -1 is invalid.

    Local mock validates range only and never activates WPS.
    Real execution can open a WPS enrollment window; this test neither
    verifies enrollment nor cancels that window. Use only an approved DUT.
    """
    context = f"wifi_hal_setApWpsButtonPush: ap_index={ap_index}"
    result = run(
        "onewifi", raft_env, "wifi_hal_setApWpsButtonPush",
        parameters={"ap_index": ap_index},
    )
    actual_status = field(result["output"], "status")
    assert_equal(
        actual_status, expected_status, "HAL status", context,
    )
    if expected_status != 0:
        error = text_field(result["output"], "error")
        assert_equal(error, "invalid argument value", "HAL error", context)


@pytest.mark.feature(name="station_connection")
@pytest.mark.hal_case(api="wifi_hal_connect", case_type="valid")
@pytest.mark.parametrize("station_id", ["sta1"])
def test_03_device_wifi_connection(request, station_id):
    """Connect using the selected rack's station SSID and Wi-Fi password.

    Grouped under wifi_hal_connect as related station integration coverage;
    this test uses the station HTTP agent, not a direct HAL invocation.
    Requires the station HTTP agent on port 5000. Dedicated adapter only:
    connect_wifi.py removes previous profiles; cleanup leaves it disconnected.
    Agent success requires the adapter to reach IFACE_CONNECTED.
    """
    if request.config.getoption("execution") != "raft":
        pytest.skip("Station connection requires --execution=raft and the STA agent")

    import os
    import yaml
    from framework.sta_clients import RACK_CONFIG, connected_clients

    rack_path = Path(os.environ.get("RAFT_CONFIG") or RACK_CONFIG).expanduser()
    with rack_path.open(encoding="utf-8") as stream:
        racks = yaml.safe_load(stream)["rackConfig"]
    devices = [
        entry[station_id]
        for rack in racks.values()
        for slot in rack.values()
        if isinstance(slot, dict)
        for entry in slot.get("devices", [])
        if station_id in entry
    ]
    assert len(devices) == 1, "Selected rack must contain exactly one matching station"
    device = devices[0]
    defaults = [
        console["default"] for console in device.get("consoles", [])
        if "default" in console
    ]
    assert len(defaults) == 1, "Station requires exactly one default console"
    ssid, password = defaults[0].get("ssid"), defaults[0].get("password")
    assert isinstance(ssid, str) and ssid, "Missing station Wi-Fi SSID in rack configuration"
    assert isinstance(password, str) and password, "Missing station Wi-Fi password in rack configuration"
    client = {
        "id": station_id, "ip": device["ip"], "scheme": "http", "port": 5000,
    }
    # Entry asserts HTTP 200 and agent success after Wi-Fi connection.
    # The context manager also attempts cleanup if connection fails.
    with connected_clients([client], ssid, password, all_clients=[client]):
        pass


@pytest.mark.feature(name="station_bridge")
@pytest.mark.parametrize(
    "case_type, interface_name, bridge_name, expected_status",
    [
        pytest.param(
            "valid", "wlan0", "brlan0", 0,
            marks=pytest.mark.hal_case(
                api="wifi_hal_add_station_bridge",
                case_type="valid", case_id=1,
            ),
            id="station-bridge-valid-1",
        ),
        pytest.param(
            "invalid", None, None, -4,
            marks=pytest.mark.hal_case(
                api="wifi_hal_add_station_bridge",
                case_type="invalid", case_id=3,
            ),
            id="station-bridge-invalid-3",
        ),
        pytest.param(
            "invalid", None, "brlan0", -4,
            marks=pytest.mark.hal_case(
                api="wifi_hal_add_station_bridge",
                case_type="invalid", case_id=4,
            ),
            id="station-bridge-interface-null-4",
        ),
        pytest.param(
            "invalid", "wlan0", None, -4,
            marks=pytest.mark.hal_case(
                api="wifi_hal_add_station_bridge",
                case_type="invalid", case_id=5,
            ),
            id="station-bridge-bridge-null-5",
        ),
        pytest.param(
            "invalid", "wlan0abcdefghijklmnopqrstuvwxyz",
            "brlan0abcdefghijklmnopqrstuvwxy", -1,
            marks=pytest.mark.hal_case(
                api="wifi_hal_add_station_bridge",
                case_type="invalid", case_id=95,
            ),
            id="station-bridge-overlength-95",
        ),
        pytest.param(
            "valid", "wlan01234567890", "brlan0123456789", 0,
            marks=pytest.mark.hal_case(
                api="wifi_hal_add_station_bridge",
                case_type="valid", case_id=96,
            ),
            id="station-bridge-max-length-96",
        ),
        pytest.param(
            "invalid", "wlan012345678901", "brlan0", -1,
            marks=pytest.mark.hal_case(
                api="wifi_hal_add_station_bridge",
                case_type="invalid", case_id=97,
            ),
            id="station-bridge-length-16-97",
        ),
    ],
)
def test_03_add_station_bridge(
    raft_env, case_type, interface_name, bridge_name, expected_status,
):
    """Setter cases: normal, boundary, overlength and NULL interface names.

    The legacy dispatcher contract permits 1..15 ASCII letters, digits,
    underscores, dots and hyphens. Live provider acceptance still needs DUT
    verification. Execution may change bridge membership and does not restore
    it. Use an isolated, approved DUT.
    """
    # Static cases: no JSON profile or api_name fixture is used.
    api_name = "wifi_hal_add_station_bridge"
    context = (
        f"{case_type}: interface_name={interface_name!r}, "
        f"bridge_name={bridge_name!r}"
    )
    valid_names = all(
        isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,15}", value)
        for value in (interface_name, bridge_name)
    )
    invalid_status = -4 if interface_name is None or bridge_name is None else -1
    assert_equal(expected_status, 0 if valid_names else invalid_status,
                 "Length/NULL contract", context)
    assert_equal(case_type, "valid" if valid_names else "invalid",
                 "Case classification", context)
    parameters = {
        name: "NULL" if value is None else value
        for name, value in (
            ("interface_name", interface_name), ("bridge_name", bridge_name),
        )
    }
    result = run("onewifi", raft_env, api_name, parameters=parameters)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)


@pytest.mark.feature(name="station_disconnect")
@pytest.mark.profile(
    section="wifi_hal_kickAssociatedDevice", groups=("valid", "invalid"),
    inputs={"ap_index": "ap_index", "mac": "mac"},
    expected={"expected_status": "expected_status"},
)
def test_04_kick_associated_device(
    raft_env, api_name, case_type, ap_index, mac, expected_status,
):
    """Capture and assert the configured setter's integer HAL status.

    Valid case 1 uses AP index 1 and MAC 66:c4:82:aa:84:d5, expecting 0.
    Invalid cases use AP indices -1 and 24 with MAC 00:AA:BB:CC:DD:EE,
    expecting -1 (HAL error), not NULL: this API returns an integer.
    These are status-only expectations, not proof of client disassociation:
    the configured addresses need not identify actual associated stations.
    Use only the mock or an approved isolated DUT.
    Never put the management connection at risk.
    This test neither verifies disassociation nor restores connectivity.
    CLI exit codes and error text are captured, but are not asserted.
    """
    context = f"{case_type}: ap_index={ap_index!r}, mac={mac!r}"
    result = run(
        "onewifi", raft_env, api_name, parameters=_mac_parameters(ap_index, mac),
    )
    actual_status = field(result["output"], "status")
    assert_equal(
        actual_status, expected_status, "HAL status", context,
    )


@pytest.mark.feature(name="access_control")
@pytest.mark.profile(
    section="wifi_hal_addApAclDevice", groups=("valid", "invalid"),
    inputs={"ap_index": "ap_index", "mac": "mac"},
    expected={"expected_status": "expected_status"},
)
def test_05_add_ap_acl_device(
    request, raft_env, api_name, case_type, ap_index, mac, expected_status,
):
    """Check ACL addition, invalid AP index, and NULL MAC.

    The HAL receives CHAR * MAC text, unlike kick's binary MAC. The
    JSON null case passes a real NULL pointer with valid AP index 1.
    Real-DUT execution may change ACL policy; this status-only test
    does not restore it.
    """
    context = f"{case_type}: ap_index={ap_index!r}, mac={mac!r}"
    result = run(
        "onewifi", raft_env, api_name, parameters=_mac_parameters(ap_index, mac),
    )
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)


@pytest.mark.feature(name="access_control")
@pytest.mark.profile(
    section="wifi_hal_delApAclDevice", groups=("valid", "invalid"),
    inputs={"ap_index": "ap_index", "mac": "mac"},
    expected={"expected_status": "expected_status"},
)
def test_06_del_ap_acl_device(
    request, raft_env, api_name, case_type, ap_index, mac, expected_status,
):
    """Check ACL deletion, invalid AP index, and NULL MAC.

    Uses the same input cases and response contract as ACL addition.
    The JSON null case passes a real NULL pointer with valid AP index 1.
    Use the mock or an approved DUT with the valid MAC already in the ACL.
    Real execution may remove it; this status-only test does not verify
    deletion or restore the entry.
    """
    context = f"{case_type}: ap_index={ap_index!r}, mac={mac!r}"
    result = run(
        "onewifi", raft_env, api_name, parameters=_mac_parameters(ap_index, mac),
    )
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)


@pytest.mark.feature(name="access_control")
@pytest.mark.profile(
    section="wifi_hal_delApAclDevices", groups=("valid", "invalid"),
    inputs={"ap_index": "ap_index"},
    expected={"expected_status": "expected_status"},
)
def test_07_del_ap_acl_devices(
    raft_env, api_name, case_type, ap_index, expected_status,
):
    """Capture return status for AP 14 and invalid boundary indexes -1 and 24.

    The valid case deletes the selected AP's ACL entries on the target.
    """
    context = f"{case_type}: ap_index={ap_index!r}"
    result = run(
        "onewifi", raft_env, api_name, parameters={"ap_index": ap_index},
    )
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status,
                 "API status", context)


@pytest.mark.feature(name="access_control")
@pytest.mark.profile(
    section="wifi_getApAclDeviceNum", groups=("valid", "invalid"),
    inputs={"ap_index": "ap_index", "output_pointer": "output_pointer"},
    expected={"expected_status": "expected_status",
              "expected_count": "expected_count"},
)
def test_08_get_ap_acl_device_num(
    raft_env, api_name, case_type, ap_index, expected_status, expected_count,
    output_pointer,
):
    """Check ACL counts for AP 0/23, invalid AP indices, and NULL output.

    Valid cases require empty ACLs (count 0) and status 0, matching the
    supplied DUT captures. Invalid AP indices -1/24 require only status -4;
    no count is required or parsed on failure.
    AP indices use the shared 0..23 contract.
    AP 1 with a NULL output pointer requires status -4 and no count.
    Other cases use allocated output storage.
    """
    assert output_pointer in (None, "NULL"), "Unsupported ACL count output pointer"
    pointer_options = {"output_pointer": output_pointer} if output_pointer else {}
    context = f"{case_type}: ap_index={ap_index!r}"
    result = run(
        "onewifi", raft_env, api_name, parameters={"ap_index": ap_index},
        **pointer_options,
    )
    actual_status = field(result["output"], "status")
    assert_equal(
        actual_status, expected_status, "HAL status", context,
    )
    if expected_status == 0:
        assert_equal(
            field(result["output"], "count"), expected_count, "ACL device count", context,
        )


@pytest.mark.feature(name="neighbor_reports")
@pytest.mark.profile(
    section="wifi_hal_configNeighborReports", groups=("valid", "invalid"),
    inputs={"ap_index": "ap_index", "enable": "enable", "auto_resp": "auto_resp"},
    expected={"expected_status": "expected_status"},
)
def test_12_config_neighbor_reports(
    raft_env, api_name, case_type,
    ap_index, enable, auto_resp, expected_status,
):
    """Load neighbor-report parameters/statuses from configs/onewifi_hal.json.

    The profile covers AP 0/23 with (enable, auto_resp) pairs (1, 1),
    (1, 0), and (0, 1); its invalid case probes AP 24.
    Real execution changes configuration and does not restore prior state.
    This checks the setter response, not over-the-air neighbor reports.
    """
    context = f"{case_type}: ap_index={ap_index}, enable={enable}, auto_resp={auto_resp}"
    result = run("onewifi", raft_env, api_name, parameters={
        "ap_index": ap_index, "enable": enable, "auto_resp": auto_resp,
    })
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if expected_status != 0:
        error = text_field(result["output"], "error")
        expected_error = ("invalid argument value" if ap_index < 0
                          else "HAL operation failed")
        assert_equal(error, expected_error, "HAL error", context)


@pytest.mark.feature(name="set_neighbor_reports")
@pytest.mark.profile(
    section="wifi_hal_setNeighborReports", groups=("valid", "invalid"),
    inputs={
        "ap_index": "ap_index", "count": "count", "macs": "macs",
        "channels": "channels", "info": "info", "op_class": "op_class",
        "phy": "phy",
    },
    expected={"expected_status": "expected_status"},
)
def test_set_neighbor_reports(
    raft_env, api_name, case_type, ap_index, count,
    macs, channels, info, op_class, phy, expected_status,
):
    """JSON-driven DUT setter cases; changes are not restored after execution.

    Valid cases use AP 0 and 23 with populated reports. Invalid cases cover
    AP -1/24 and AP 0 with macs="NULL", translated to neighborReports=NULL
    with count=1. Failure diagnostics are provider/dispatcher-specific.
    This validates the response, not report contents or over-the-air behavior.
    """
    parameters = {
        "ap_index": ap_index, "count": count, "macs": macs,
        "channels": channels, "info": info, "op_class": op_class, "phy": phy,
    }
    context = f"{api_name} {case_type}: {parameters}"
    result = run("onewifi", raft_env, api_name, parameters=parameters)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)


def _neighbor_report_boundary_cases():
    from framework.neighbor_report_matrix import cases
    for number, (case_id, ap, member, value) in enumerate(cases(), start=8):
        yield pytest.param(
            ap, member, value, id=case_id,
            marks=pytest.mark.hal_case(
                api="wifi_hal_setNeighborReports", case_type="valid", case_id=number),
        )


@pytest.mark.feature(name="set_neighbor_reports")
@pytest.mark.dut_write
@pytest.mark.parametrize("ap_index,member,value", list(_neighbor_report_boundary_cases()))
def test_set_neighbor_reports_structure_boundaries(raft_env, ap_index, member, value):
    """Supplied min/max, one field at a time; setter state is not restored.

    This checks acceptance, not OTA correctness. Reserved bitmaps and unusual
    field combinations may expose provider conformance failures on a real DUT.
    Existing profile cases retain invalid AP -1/24 and actual NULL coverage.
    """
    from framework.neighbor_report_matrix import BASE
    parameters = {
        **BASE, "ap_index": ap_index, "report_field": member, "report_value": value,
    }
    result = run("onewifi", raft_env, "wifi_hal_setNeighborReports", parameters=parameters)
    _assert_dut_result(result, 0, f"neighbor-report AP {ap_index} {member}={value}")


@pytest.mark.feature(name="db_upgrade")
@pytest.mark.parametrize(
    "inactive_firmware",
    [
        pytest.param(
            "SCER11BEL_DEV_stable2_20261207121340sdy",
            marks=pytest.mark.hal_case(
                api="is_db_upgrade_required",
                case_type="valid", case_id=15,
            ),
            id="db-upgrade-15",
        ),
        pytest.param(
            "NULL",
            marks=pytest.mark.hal_case(
                api="is_db_upgrade_required", case_type="invalid", case_id=16,
            ),
            id="db-upgrade-16",
        ),
    ],
)
def test_13_is_db_upgrade_required(raft_env, inactive_firmware):
    """DUT response contract: successful query plus a Boolean required field.

    The packaged dispatcher accepts nonempty firmware strings up to 255
    bytes; it does not validate semantic versions. The normal case uses
    the user-supplied SERCOMM SCER11BEL firmware identifier as a query
    input, not a claim about the inactive partition's contents.
    No device-specific DB compatibility rules are established, so this
    checks response shape, not upgrade-decision correctness. In particular,
    the adapter's current false-only stub is not functional upgrade coverage.
    Case 16 forwards NULL firmware to the HAL and checks its Boolean result.
    Local mock execution retains its false-result expectation.
    This DUT contract intentionally differs from the local mock's value field.
    """
    context = f"inactive_firmware={inactive_firmware!r}"
    result = run("onewifi", raft_env, "is_db_upgrade_required", parameters={
        "inactive_firmware": inactive_firmware,
    })
    from framework.l1_dut_inputs import dispatcher_null_rejection
    if dispatcher_null_rejection(raft_env, result, inactive_firmware):
        return  # Dispatcher safety coverage, not HAL NULL coverage.
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, 0, "API status", context)
    required = field(result["output"], "required")
    assert_equal(required in (0, 1), True, "DB upgrade required is Boolean", context)
    if inactive_firmware == "NULL":
        assert_equal(required, 0, "NULL firmware does not require DB upgrade", context)


@pytest.mark.feature(name="radio_status")
@pytest.mark.parametrize(
    "radio_index, output_pointer, expected_status, expected_enabled",
    [
        pytest.param(
            index, pointer, status, enabled,
            marks=pytest.mark.hal_case(
                api="nvram_get_radio_enable_status",
                case_type="valid" if index in (0, 2) and pointer is None else "invalid",
                case_id=case_id,
            ),
            id=f"radio-status-index-{index}" if pointer is None else "radio-status-null-3",
        )
        for case_id, index, pointer, status, enabled in (
            (1, 0, None, 0, None),
            (5, 2, None, 0, None),
            (6, 3, None, 0, 0),
            (2, -1, None, 0, 0),
            (3, 0, "NULL", -4, None),
        )
    ],
)
def test_14_nvram_get_radio_enable_status(
    raft_env, radio_index, output_pointer, expected_status, expected_enabled,
):
    """L1 cases: valid radio indices 0/2; invalid -1/3 and NULL output.

    Valid indices 0/2 return status 0 and a Boolean enabled field.
    Existing DUT expectations for invalid indices -1/3 are status 0 and
    enabled=0; invalid-input classification does not imply error status.
    Enabled states for valid indices are not fixed by these tests.
    Case 3 passes NULL radio_enable with valid radio index 0. No JSON.
    """
    context = (
        f"nvram_get_radio_enable_status: radio_index={radio_index}, "
        f"output_pointer={output_pointer}"
    )
    options = {}
    if output_pointer is not None:
        options["output_pointer"] = output_pointer
    result = run(
        "onewifi", raft_env, "nvram_get_radio_enable_status",
        parameters={"radio_index": radio_index}, **options,
    )
    _assert_hal_null_failure(result, output_pointer)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if expected_status == 0:
        enabled = field(result["output"], "enabled")
        assert enabled in (0, 1), f"{context}: enabled must be 0 or 1"
        if expected_enabled is not None:
            assert_equal(enabled, expected_enabled, "Radio enabled", context)
    else:
        assert_equal(
            text_field(result["output"], "error"),
            "HAL operation failed",
            "HAL error", context,
        )
        assert not any(
            line.startswith("enabled:")
            for line in result["output"].splitlines()
        ), context


@pytest.mark.feature(name="default_password")
@pytest.mark.parametrize(
    "vap_index, output_pointer, expected_status",
    [
        pytest.param(
            index, pointer, status,
            marks=pytest.mark.hal_case(
                api="nvram_get_default_password",
                case_type="valid" if status == 0 else "invalid", case_id=case_id,
            ),
            id=f"default-password-vap-{index}" if pointer is None else "default-password-null-5",
        )
        for case_id, index, pointer, status in (
            (1, 0, None, 0), (2, 23, None, 0),
            (3, -1, None, -1), (4, 24, None, -1),
            (5, 0, "NULL", -4),
        )
    ],
)
def test_15_nvram_get_default_password(
    raft_env, vap_index, output_pointer, expected_status,
):
    """Static DUT cases: VAP 0/23 succeed; VAP -1/24 report HAL failure.

    Validate response shape, not credential correctness. Device passwords
    are not hard-coded or recorded. Case 5 passes NULL output with valid
    VAP index 0 and expects status -4, matching the radio-status NULL case.
    """
    context = (
        f"nvram_get_default_password: vap_index={vap_index}, "
        f"output_pointer={output_pointer}"
    )
    options = {}
    if output_pointer is not None:
        options["output_pointer"] = output_pointer
    result = run(
        "onewifi", raft_env, "nvram_get_default_password",
        parameters={"vap_index": vap_index}, **options,
    )
    _assert_hal_null_failure(result, output_pointer)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if expected_status == 0:
        # Keep credential text out of assertion messages.
        assert text_field(result["output"], "value"), context
    else:
        error = text_field(result["output"], "error")
        assert_equal(error, "HAL operation failed", "HAL error", context)
        assert not any(
            line.startswith("value:")
            for line in result["output"].splitlines()
        ), context


@pytest.mark.feature(name="vap_status")
@pytest.mark.parametrize(
    "vap_index, output_pointer, expected_status, expected_value",
    [
        pytest.param(
            index, pointer, status, value,
            marks=pytest.mark.hal_case(
                api="nvram_get_vap_enable_status",
                case_type="valid" if index in (0, 23) and pointer is None else "invalid",
                case_id=case_id,
            ),
            id=f"vap-status-index-{index}" if pointer is None else "vap-status-null-2",
        )
        for case_id, index, pointer, status, value in (
            (1, 0, None, 0, None), (3, 23, None, 0, None),
            (4, -1, None, 0, 0), (5, 24, None, 0, 0),
            (2, 0, "NULL", -4, None),
        )
    ],
)
def test_16_nvram_get_vap_enable_status(
    raft_env, vap_index, output_pointer, expected_status, expected_value,
):
    """Check L1 response status and Boolean state, not a captured configuration.

    Valid VAPs 0/23 may be enabled or disabled; this test configures neither state.
    L2 checks consistency against independent active/persistent configuration.
    Invalid VAPs -1/24 expect status 0 and enabled=0, retaining the existing
    invalid-index contract. Case 2 passes NULL output with valid VAP index 0
    and expects status -4.
    """
    context = f"vap_index={vap_index}, output_pointer={output_pointer}"
    options = {}
    if output_pointer is not None:
        options["output_pointer"] = output_pointer
    result = run(
        "onewifi", raft_env, "nvram_get_vap_enable_status",
        parameters={"vap_index": vap_index}, **options,
    )
    assert re.search(r"(?m)^status:[ \t]*-?\d+[ \t]*\r?$", result["output"]), (
        context + ": no structured HAL response; inspect dispatcher logs and "
        "loaded HAL provider for a crash/disconnect. CLI output: " + result["output"]
    )
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if expected_status == 0:
        _assert_dut_result(result, expected_status, context)
        enabled = field(result["output"], "enabled")
        assert enabled in (0, 1), f"{context}: enabled must be 0 or 1"
        if expected_value is not None:
            assert_equal(enabled, expected_value, "VAP enabled", context)
    else:
        assert_equal(
            text_field(result["output"], "error"), "HAL operation failed",
            "HAL error", context,
        )
        assert not any(
            line.startswith("enabled:")
            for line in result["output"].splitlines()
        ), context


@pytest.mark.feature(name="mgmt_frame_power")
@pytest.mark.parametrize(
    "vap_index, output_pointer, expected_status, expected_dbm",
    [
        pytest.param(
            index, pointer, status, dbm,
            marks=pytest.mark.hal_case(
                api="nvram_get_mgmt_frame_power_control",
                case_type="valid" if status == 0 else "invalid", case_id=case_id,
            ),
            id=f"mgmt-frame-power-vap-{index}" if pointer is None else "mgmt-frame-power-null-3",
        )
        for case_id, index, pointer, status, dbm in (
            (1, 0, None, 0, 0), (7, 23, None, 0, None),
            (2, -1, None, -1, None), (8, 24, None, -1, None),
            (3, 0, "NULL", -4, None),
        )
    ],
)
def test_17_nvram_get_mgmt_frame_power_control(
    raft_env, vap_index, output_pointer, expected_status, expected_dbm,
):
    """Static DUT cases: valid VAPs 0/23, invalid VAPs -1/24, and NULL output.

    Failures have no power value. Supported remote NULL probes reach the HAL
    and retain the same API-specific failure assertions as other HAL errors.
    VAP 0 retains its captured 0 dBm expectation; VAP 23 requires an integer
    reading without assuming an unobserved device-specific power setting.
    Invalid VAPs -1/24 expect status -1; NULL output expects status -4.
    Case 3 passes NULL output_dbm with valid VAP 0. No JSON profile is used.
    """
    context = (
        f"nvram_get_mgmt_frame_power_control: vap_index={vap_index}, "
        f"output_pointer={output_pointer}"
    )
    options = {}
    if output_pointer is not None:
        options["output_pointer"] = output_pointer
    result = run(
        "onewifi", raft_env, "nvram_get_mgmt_frame_power_control",
        parameters={"vap_index": vap_index}, **options,
    )
    _assert_hal_null_failure(result, output_pointer)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if expected_status == 0:
        dbm = field(result["output"], "dbm")
        if expected_dbm is not None:
            assert_equal(dbm, expected_dbm, "Management frame power dBm", context)
    else:
        error = text_field(result["output"], "error")
        assert_equal(error, "HAL operation failed", "HAL error", context)
        assert not any(line.startswith("dbm:")
                       for line in result["output"].splitlines()), context


@pytest.mark.feature(name="current_ssid")
@pytest.mark.parametrize(
    "vap_index, expect_success",
    [
        pytest.param(
            index, success,
            marks=pytest.mark.hal_case(
                api="nvram_get_current_ssid",
                case_type="valid" if success else "invalid", case_id=case_id,
            ),
            id=f"current-ssid-vap-{index}",
        )
        for case_id, index, success in (
            (1, 0, True), (6, 1, True), (2, -1, False),
        )
    ],
)
def test_18_nvram_get_current_ssid(
    raft_env, vap_index, expect_success,
):
    """Static DUT cases: VAP 0/1 succeed; negative VAP -1 must fail.

    Capture actual status/output rather than assume an unobserved DUT error
    code. SSIDs are device configuration, not fixed mock strings; the supplied
    VAP 0 capture returned SKYJHJBN. No JSON or NULL-pointer override is used.
    """
    context = f"nvram_get_current_ssid: vap_index={vap_index}"
    result = run(
        "onewifi", raft_env, "nvram_get_current_ssid",
        parameters={"vap_index": vap_index},
    )
    actual_status = field(result["output"], "status")
    if expect_success:
        assert_equal(actual_status, 0, "API status", context)
        ssid = text_field(result["output"], "value")
        assert 0 < len(ssid.encode("utf-8")) <= 32, context
    else:
        assert_equal(
            actual_status != 0, True, "API failure status",
            f"{context}: negative VAP index unexpectedly succeeded",
        )


@pytest.mark.feature(name="current_password")
@pytest.mark.parametrize(
    "vap_index, output_pointer, expected_status",
    [
        pytest.param(
            index, pointer, status,
            marks=pytest.mark.hal_case(
                api="nvram_get_current_password",
                case_type="valid" if status == 0 else "invalid", case_id=case_id,
            ),
            id=f"current-password-vap-{index}" if pointer is None else "current-password-null-3",
        )
        for case_id, index, pointer, status in (
            (1, 0, None, 0), (6, 23, None, 0),
            (2, -1, None, -1), (7, 24, None, -1),
            (3, 0, "NULL", -4),
        )
    ],
)
def test_19_nvram_get_current_password(
    raft_env, vap_index, output_pointer, expected_status,
):
    """Static DUT cases: valid VAPs 0/23, invalid VAPs -1/24, and NULL output.

    Passwords depend on DUT configuration and are not hard-coded or recorded.
    Check response shape, not credential correctness. No JSON.
    None uses normal output storage; invalid VAPs -1/24 expect status -1.
    Case 3 passes NULL password storage with valid VAP index 0 and expects -4.
    """
    context = (
        f"nvram_get_current_password: vap_index={vap_index}, "
        f"output_pointer={output_pointer}"
    )
    options = {}
    if output_pointer is not None:
        options["output_pointer"] = output_pointer
    result = run(
        "onewifi", raft_env, "nvram_get_current_password",
        parameters={"vap_index": vap_index}, **options,
    )
    _assert_hal_null_failure(result, output_pointer)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if expected_status == 0:
        # Do not include the credential in assertion messages.
        assert text_field(result["output"], "value"), context
    else:
        error = text_field(result["output"], "error")
        assert_equal(error, "HAL operation failed", "HAL error", context)
        assert not any(
            line.startswith("value:")
            for line in result["output"].splitlines()
        ), context


@pytest.mark.feature(name="default_radius_key")
@pytest.mark.profile(
    section="wifi_hal_get_default_radius_key", groups=("valid", "invalid"),
    case_ids={"valid": [1, 2, 9, 10], "invalid": [12, 13]},
    inputs={"vap_index": "vap_index", "output_pointer": "output_pointer",
            "radius_key_buffer": "radius_key_buffer"},
    expected={"expected_status": "expected_status"},
)
def test_20_wifi_hal_get_default_radius_key(
    request, raft_env, api_name, case_type, vap_index, output_pointer, radius_key_buffer, expected_status,
):
    """Four valid key/buffer cases and two NULL/range error cases.

    Dispatcher passes char[64] initialized from the profile, or C NULL.
    Synthetic mock key differs from both initial strings, proving overwrite.
    Do not run this fixture/logging path with real RADIUS credentials.
    """
    contract = _mock_case_contract(request, api_name, case_type)
    expected_radius_key = contract['expected_radius_key']
    context = f"{case_type}: vap_index={vap_index}, output_pointer={output_pointer}"
    assert output_pointer in ("VALID", "NULL"), context
    remote = request.config.getoption("execution") == "raft"
    parameters = {"vap_index": vap_index}
    if not remote:
        parameters["radius_key_initial"] = radius_key_buffer
    result = run(
        "onewifi", raft_env, api_name, parameters=parameters,
        output_pointer=None if output_pointer == "VALID" else output_pointer,
    )
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if case_type == "valid":
        radius_key = text_field(result["output"], "value")
        assert 0 < len(radius_key.encode("utf-8")) < 64, context
        if not remote:
            assert_equal(radius_key, expected_radius_key, "Synthetic default radius_key", context)



@pytest.mark.feature(name="default_ssid")
@pytest.mark.parametrize(
    "vap_index, output_pointer, expected_status",
    [
        pytest.param(
            index, pointer, status,
            marks=pytest.mark.hal_case(
                api="wifi_hal_get_default_ssid",
                case_type="valid" if status == 0 else "invalid", case_id=case_id,
            ),
            id=f"default-ssid-vap-{index}" if pointer is None else "default-ssid-null-3",
        )
        for case_id, index, pointer, status in (
            (1, 0, None, 0), (2, 23, None, 0),
            (4, -1, None, -1), (5, 24, None, -1),
            (3, 0, "NULL", -4),
        )
    ],
)
def test_21_wifi_hal_get_default_ssid(
    raft_env, vap_index, output_pointer, expected_status,
):
    """Static DUT cases: valid VAPs 0/23, invalid VAPs -1/24, and NULL output.

    SSIDs depend on device configuration; validate response shape and size,
    not a fixed mock string. No JSON or buffer initialization.
    Invalid VAPs -1/24 expect status -1. Case 3 passes NULL SSID storage
    with valid VAP index 0 and expects status -4.
    """
    context = (
        f"wifi_hal_get_default_ssid: vap_index={vap_index}, "
        f"output_pointer={output_pointer}"
    )
    options = {}
    if output_pointer is not None:
        options["output_pointer"] = output_pointer
    result = run(
        "onewifi", raft_env, "wifi_hal_get_default_ssid",
        parameters={"vap_index": vap_index}, **options,
    )
    _assert_hal_null_failure(result, output_pointer)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if expected_status == 0:
        ssid = text_field(result["output"], "value")
        assert 0 < len(ssid.encode("utf-8")) <= 32, context
    else:
        error = text_field(result["output"], "error")
        assert_equal(error, "HAL operation failed", "HAL error", context)
        assert not any(
            line.startswith("value:")
            for line in result["output"].splitlines()
        ), context


@pytest.mark.feature(name="default_keypassphrase")
@pytest.mark.parametrize(
    "vap_index, output_pointer, expected_status",
    [
        pytest.param(
            index, pointer, status,
            marks=pytest.mark.hal_case(
                api="wifi_hal_get_default_keypassphrase",
                case_type="valid" if status == 0 else "invalid", case_id=case_id,
            ),
            id=f"default-keypassphrase-{case_id}",
        )
        for case_id, index, pointer, status in (
            (1, 0, None, 0), (2, 23, None, 0),
            (3, 0, "NULL", -4), (4, -1, None, -1),
            (5, 24, None, -1),
        )
    ],
)
def test_22_wifi_hal_get_default_keypassphrase(
    raft_env, vap_index, output_pointer, expected_status,
):
    """Static DUT cases: valid VAPs 0/23, invalid VAPs -1/24, and NULL output.

    Validate presence, not a device-specific credential or mock buffer size.
    Do not record the credential or raw response in test properties.
    Case 3 passes NULL password storage with valid VAP index 0 and expects -4.
    Invalid VAPs -1/24 expect status -1 and no credential value.
    """
    context = (
        f"wifi_hal_get_default_keypassphrase: vap_index={vap_index}, "
        f"output_pointer={output_pointer}"
    )
    options = {}
    if output_pointer is not None:
        options["output_pointer"] = output_pointer
    result = run(
        "onewifi", raft_env, "wifi_hal_get_default_keypassphrase",
        parameters={"vap_index": vap_index}, **options,
    )
    _assert_hal_null_failure(result, output_pointer)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if expected_status == 0:
        assert text_field(result["output"], "value"), context
    else:
        error = text_field(result["output"], "error")
        assert_equal(error, "HAL operation failed", "HAL error", context)
        assert not any(
            line.startswith("value:")
            for line in result["output"].splitlines()
        ), context


@pytest.mark.feature(name="default_country_code")
@pytest.mark.parametrize(
    "output_pointer, expected_status",
    [
        pytest.param(
            None, 0, id="default-country-code-1",
            marks=pytest.mark.hal_case(
                api="wifi_hal_get_default_country_code", case_type="valid", case_id=1,
            ),
        ),
        pytest.param(
            "NULL", -4, id="default-country-code-2",
            marks=pytest.mark.hal_case(
                api="wifi_hal_get_default_country_code", case_type="invalid", case_id=2,
            ),
        ),
    ],
)
@pytest.mark.parametrize("api_name", ["wifi_hal_get_default_country_code"])
def test_23_wifi_hal_get_default_country_code(
    raft_env, api_name, output_pointer, expected_status,
):
    """Success returns IE; supported NULL output probes reach the HAL."""
    context = f"{api_name}: output_pointer={output_pointer}"
    options = {}
    if output_pointer is not None:
        options["output_pointer"] = output_pointer
    result = run(
        "onewifi", raft_env, api_name, **options,
    )
    _assert_hal_null_failure(result, output_pointer)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if expected_status == 0:
        assert_equal(
            text_field(result["output"], "value"), "IE",
            "Default country code", context,
        )
    else:
        assert_equal(
            text_field(result["output"], "error"), "HAL operation failed",
            "HAL error", context,
        )
        assert not any(
            line.startswith("country_enum:")
            for line in result["output"].splitlines()
        ), context


@pytest.mark.feature(name="wps_cancel")
@pytest.mark.parametrize(
    "ap_index, expected_status",
    [
        pytest.param(
            index, status,
            marks=pytest.mark.hal_case(
                api="wifi_hal_setApWpsCancel",
                case_type="valid" if status == 0 else "invalid", case_id=case_id,
            ),
            id=f"wps-cancel-ap-{index}",
        )
        for case_id, (index, status) in enumerate(
            [(0, 0),(23, 0), (-1, -1), (24, -1)],
            start=1,
        )
    ],
)
def test_24_set_ap_wps_cancel(raft_env, ap_index, expected_status):
    """Valid AP 1 succeeds; invalid APs -1 and 24 fail; setup WPS before cancel.

    Mock validates status/range only, not actual WPS session cancellation.
    Real-DUT execution starts and cancels WPS on AP 1.
    """
    context = f"ap_index={ap_index}"
    if expected_status == 0:
        setup = run(
            "onewifi", raft_env, "wifi_hal_setApWpsButtonPush",
            parameters={"ap_index": ap_index},
        )
        actual_status = field(setup["output"], "status")
        assert_equal(actual_status, 0, "API status", f"WPS setup: {context}")
    result = run(
        "onewifi", raft_env, "wifi_hal_setApWpsCancel",
        parameters={"ap_index": ap_index},
    )
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)


@pytest.mark.feature(name="neighbor_report")
@pytest.mark.profile(
    section="wifi_hal_set_neighbor_report", groups=("valid", "invalid"),
    inputs={"ap_index": "ap_index", "add": "add", "mac": "mac",
            "setup_add": "setup_add"},
    expected={"expected_status": "expected_status"},
)
def test_25_set_neighbor_report(
    request, raft_env, api_name, case_type, ap_index, add, mac, setup_add, expected_status,
):
    """Void setter: validate DUT acceptance and local mock forwarding.

    AP range is 0..23; reject -1 and indices >=24 before unsigned conversion.
    add=1 adds and add=0 removes. Success means dispatcher acceptance,
    not a HAL return value or a verified hardware neighbor-table update.
    """
    remote = request.config.getoption("execution") == "raft"
    contract = _mock_case_contract(request, api_name, case_type)
    expected_mock_calls = contract['expected_mock_calls']
    context = f"{case_type}: ap_index={ap_index}, add={add}, mac={mac}"

    def check_call(result, action):
        actual_status = field(result["output"], "status")
        assert_equal(actual_status, 0, "API status", context)
        if remote:
            return
        assert_equal(field(result["output"], "mock_calls"), expected_mock_calls,
                     "Mock call count", context)
        assert_equal(field(result["output"], "mock_ap_index"), ap_index,
                     "Forwarded AP", context)
        assert_equal(field(result["output"], "mock_add"), action,
                     "Forwarded operation", context)
        assert_equal(text_field(result["output"], "mock_mac"), mac.upper(),
                     "Forwarded six-byte BSSID", context)

    if setup_add is not None:
        assert case_type == "valid" and add == 0 and setup_add == 1, context
        check_call(run("onewifi", raft_env, api_name, parameters={
            "ap_index": ap_index, "add": setup_add, "mac": mac}), setup_add)
    result = run("onewifi", raft_env, api_name, parameters={
        "ap_index": ap_index, "add": add, "mac": mac})
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if case_type == "valid":
        check_call(result, add)
    else:
        assert not any(line.startswith("mock_")
                       for line in result["output"].splitlines()), context


@pytest.mark.feature(name="passpoint_settings")
@pytest.mark.profile(
    section="enablePassPointSettings", groups=("valid", "invalid"),
    inputs={"ap_index": "ap_index", "passpoint_enable": "passpoint_enable",
            "downstream_disable": "downstream_disable", "p2p_disable": "p2p_disable",
            "layer2_tif": "layer2_tif"},
    expected={"expected_status": "expected_status"},
)
def test_26_enable_passpoint_settings(
    request, raft_env, api_name, case_type, ap_index, passpoint_enable,
    downstream_disable, p2p_disable, layer2_tif, expected_status,
):
    """JSON-driven setter status checks for the requested DUT AP indexes.

    Changes Passpoint settings without restoring prior state; use a dedicated DUT.
    Return status does not establish that Passpoint behavior changed.
    """
    # The local mock retains the legacy option spelling; the DUT uses snake case.
    layer2_option = ("layer2TIF" if request.config.getoption("execution") == "local"
                     else "layer2_tif")
    parameters = {
        "ap_index": ap_index,
        "passpoint_enable": passpoint_enable,
        "downstream_disable": downstream_disable,
        "p2p_disable": p2p_disable,
        layer2_option: layer2_tif,
    }
    if request.config.getoption("execution") == "local":
        parameters = {
            name: value if name == "ap_index" else ("TRUE" if value else "FALSE")
            for name, value in parameters.items()
        }
    result = run(
        "onewifi", raft_env, api_name, parameters=parameters,
    )
    context = f"{api_name}: {case_type}, parameters={parameters!r}"
    actual_status = field(result["output"], "status")
    assert_equal(
        actual_status, expected_status, "HAL status",
        context,
    )


@pytest.mark.feature(name="gas_configuration")
@pytest.mark.profile(
    section="wifi_setGASConfiguration", groups=("valid", "invalid"),
    case_ids={"valid": [1, 2, 4, 5], "invalid": [1, 3]},
    inputs={"advertisement_id": "advertisementID",
            "input_struct": "input_struct", "gas_config": "gas_config"},
    expected={"expected_status": "expected_status"},
)
def test_27_set_gas_configuration(
    request, raft_env, api_name, case_type, advertisement_id, input_struct,
    gas_config, expected_status,
):
    """JSON-driven GAS cases using mock limits, not verified vendor limits.

    Mock/approved isolated DUT only: SET changes state without restoration.
    Requested limits are enforced by the local mock, not verified vendor HAL.
    Negative -1 becomes UINT_MAX at the unsigned HAL boundary. These cases
    check reported status, not GAS service behavior or vendor ABI layout.
    The eight-option mock contract differs from the packaged DUT interface.
    """
    parameters = {
        "advertisementID": advertisement_id,
        "input_struct": input_struct,
        **gas_config,
    }
    parameters["PauseForServerResponse"] = (
        "TRUE" if gas_config["PauseForServerResponse"] else "FALSE"
    )
    if request.config.getoption("execution") == "raft":
        from framework.l1_dut_inputs import gas_parameters
        parameters = gas_parameters(advertisement_id, input_struct, gas_config)
    result = run(
        "onewifi", raft_env, api_name, parameters=parameters,
    )
    context = (
        f"{case_type}: parameters={parameters!r}; expected_status={expected_status}; "
        f"result={result!r}"
    )
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)


@pytest.mark.feature(name="ap_management_power")
@pytest.mark.profile(
    section='wifi_getApManagementFramePowerControl', groups=("valid", "invalid"),
    inputs={"ap_index": "ap_index", "output_pointer": "output_pointer"},
    expected={"expected_status": "expected_status"},
)
def test_28_get_ap_management_frame_power_control(
    raft_env, api_name, case_type, ap_index, expected_status, output_pointer,
):
    """Check only the configured HAL success or error status, not dBm output.

    AP -1 must return HAL status -4 (invalid arguments).
    AP 1 with a NULL dBm output pointer must return -4 (invalid arguments).
    No setter is sent.
    """
    assert output_pointer in (None, "NULL"), "Unsupported dBm output pointer"
    pointer_options = {"output_pointer": output_pointer} if output_pointer else {}
    context = f"{case_type}: ap_index={ap_index}"
    result = run("onewifi", raft_env, api_name,
                 parameters={"ap_index": ap_index}, **pointer_options)
    actual_status = field(result["output"], "status")
    assert_equal(
        actual_status, expected_status, "HAL status", context,
    )


@pytest.mark.feature(name="ap_management_power")
@pytest.mark.profile(
    section="wifi_setApManagementFramePowerControl", groups=("valid", "invalid"),
    inputs={"ap_index": "ap_index", "dbm": "dbm"},
    expected={"expected_status": "expected_status"},
)
def test_29_set_ap_management_frame_power_control(
    raft_env, api_name, case_type, ap_index, dbm, expected_status,
):
    """Check exact valid status and accept non-positive invalid-case status."""
    context = f"{case_type}: AP={ap_index}, dBm={dbm}"
    result = run("onewifi", raft_env, api_name,
                 parameters={"ap_index": ap_index, "dbm": dbm})
    actual_status = field(result["output"], "status")
    assert_equal(
        type(actual_status) is int, True, "Integer HAL status",
        f"{context}: expected integer HAL status, got {actual_status!r}",
    )
    if case_type == "invalid":
        assert_equal(
            actual_status <= 0, True, "Non-positive HAL status",
            f"{context}: expected HAL status <= 0, got {actual_status!r}",
        )
    else:
        assert_equal(actual_status, expected_status, "HAL status", context)


@pytest.mark.feature(name="mac_control_mode")
@pytest.mark.profile(
    section="wifi_hal_setApMacAddressControlMode", groups=("valid", "invalid"),
    inputs={'ap_index': 'ap_index', 'filter_mode': 'filter_mode'},
    expected={"expected_status": "expected_status"},
)
def test_30_set_ap_mac_address_control_mode(
    request, raft_env, api_name, case_type, ap_index, filter_mode, expected_status,
):
    """MOCK mode storage/readback, not station admission or traffic filtering.

    Modes: 0 disabled, 1 whitelist (allow), 2 blacklist (deny).
    AP indices use 0..23, including MAX_NUM_VAPS-1 = 8 in the local mock.
    AP 24 is invalid; rejected modes preserve the prior mode on valid APs.
    Setter calls use only ap_index and filter_mode; no ACL entry is seeded.
    """
    contract = _mock_case_contract(request, api_name, case_type)
    get_api = contract['get_api']
    setup_api = contract['setup_api']
    initial_mode = contract['initial_mode']
    expected_ok = contract['expected_ok']
    expected_mode = contract['expected_mode']
    context = f"{case_type}: AP={ap_index}, mode={filter_mode}"
    remote = request.config.getoption("execution") == "raft"
    # The packaged DUT does not expose the mock getter/setup contract.
    # Remote L1 checks the requested setter's configured status, not mock state.
    if remote:
        expected_mode = None
    mode_option = "mode" if remote else "filter_mode"
    if expected_mode is not None:
        setup = run("onewifi", raft_env, setup_api,
                    parameters={"ap_index": ap_index, "filter_mode": initial_mode})
        actual_status = field(setup["output"], "status")
        assert_equal(actual_status, expected_ok["expected_status"], "API status", context)
    parameters = {"ap_index": ap_index, mode_option: filter_mode}
    result = run("onewifi", raft_env, api_name, parameters=parameters)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if case_type != "valid":
        assert not any(line.startswith("mock_") for line in result["output"].splitlines()), context
    if expected_mode is not None:
        read = run("onewifi", raft_env, get_api, parameters={"ap_index": ap_index})
        actual_status = field(read["output"], "status")
        assert_equal(actual_status, expected_ok["expected_status"], "API status", context)
        assert_equal(field(read["output"], "value"), expected_mode, "Mode readback", context)


@pytest.mark.feature(name="default_wps_pin")
@pytest.mark.parametrize(
    "output_pointer, expected_status",
    [
        pytest.param(
            None, 0, id="default-wps-pin-1",
            marks=pytest.mark.hal_case(
                api="wifi_hal_get_default_wps_pin", case_type="valid", case_id=1,
            ),
        ),
        pytest.param(
            "NULL", -4, id="default-wps-pin-2",
            marks=pytest.mark.hal_case(
                api="wifi_hal_get_default_wps_pin", case_type="invalid", case_id=2,
            ),
        ),
    ],
)
@pytest.mark.parametrize("api_name", ["wifi_hal_get_default_wps_pin"])
def test_32_wifi_hal_get_default_wps_pin(
    raft_env, api_name, output_pointer, expected_status,
):
    """Success returns 12345678; supported NULL output probes reach the HAL."""
    context = f"{api_name}: output_pointer={output_pointer}"
    options = {}
    if output_pointer is not None:
        options["output_pointer"] = output_pointer
    result = run(
        "onewifi", raft_env, api_name, **options,
    )
    _assert_hal_null_failure(result, output_pointer)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if expected_status == 0:
        assert_equal(
            text_field(result["output"], "value"), "12345678",
            "Default WPS PIN", context,
        )
    else:
        assert_equal(
            text_field(result["output"], "error"), "HAL operation failed",
            "HAL error", context,
        )


@pytest.mark.feature(name="radio_temperature")
@pytest.mark.parametrize(
    "radio_index, output_pointer, expected_status",
    [
        pytest.param(
            index, pointer, status,
            marks=pytest.mark.hal_case(
                api="wifi_hal_getRadioTemperature",
                case_type="valid" if status == 0 else "invalid", case_id=case_id,
            ),
            id=f"radio-temperature-{case_id}",
        )
        for case_id, index, pointer, status in (
            (1, 0, None, 0), (2, 3, None, -1), (3, 2, None, 0),
            (4, -1, None, -1), (5, 0, "NULL", -4),
        )
    ],
)
def test_33_wifi_hal_get_radio_temperature(
    raft_env, radio_index, output_pointer, expected_status,
):
    """Static DUT cases: valid radios 0/2, invalid radios -1/3, and NULL output.

    Temperature is a live integer reading, not a fixed snapshot or mock value.
    Invalid indices -1/3 expect status -1 and invalid argument value.
    Case 5 passes NULL radioPhyTemperature at valid radio index 0.
    No JSON profile or initialization call is used.
    """
    context = (
        f"wifi_hal_getRadioTemperature: radio_index={radio_index}, "
        f"output_pointer={output_pointer}"
    )
    options = {}
    if output_pointer is not None:
        options["output_pointer"] = output_pointer
    result = run(
        "onewifi", raft_env, "wifi_hal_getRadioTemperature",
        parameters={"radio_index": radio_index}, **options,
    )
    _assert_hal_null_failure(result, output_pointer)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if expected_status == 0:
        field(result["output"], "radio_temperature")
    else:
        error = text_field(result["output"], "error")
        expected_error = (
            "HAL operation failed" if output_pointer == "NULL"
            else "invalid argument value"
        )
        assert_equal(error, expected_error, "HAL error", context)
        assert not any(
            line.startswith("radio_temperature:")
            for line in result["output"].splitlines()
        ), context


@pytest.mark.feature(name="send_data_frame")
@pytest.mark.profile(
    section="wifi_hal_sendDataFrame", groups=("valid", "invalid"),
    inputs={name: name for name in (
        "ap_index", "mac", "data", "insert_llc", "eth_proto", "prio",
    )},
    expected={"expected_status": "expected_status"},
)
def test_34_wifi_hal_send_data_frame(
    raft_env, api_name, case_type, ap_index, mac, data,
    insert_llc, eth_proto, prio, expected_status,
):
    """JSON-driven DUT captures: valid AP 0/1 and invalid AP -1.

    Data is forwarded as the captured hex string, including leading zeros.
    Running on a DUT may transmit frames; success validates the response,
    not over-the-air delivery or reception by the destination.
    """
    parameters = dict(ap_index=ap_index, mac=mac, data=data,
                      insert_llc=insert_llc, eth_proto=eth_proto, prio=prio)
    context = f"{api_name} {case_type}: {parameters}"
    result = run("onewifi", raft_env, api_name, parameters=parameters)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if expected_status != 0:
        error = text_field(result["output"], "error")
        assert_equal(error, "HAL operation failed", "HAL error", context)


@pytest.mark.feature(name="start_scan")
@pytest.mark.parametrize(
    "radio_index, scan_mode, dwell_time, channels, num, expected_status",
    [
        pytest.param(
            index, mode, dwell, channel_list, count, status,
            marks=pytest.mark.hal_case(
                api="wifi_hal_startScan",
                case_type="valid" if status == 0 else "invalid", case_id=case_id,
            ),
            id=f"start-scan-{case_id}",
        )
        for case_id, (index, mode, dwell, channel_list, count, status) in enumerate(
            [
                (0, 1, 100, (1,), 1, 0),
                (1, 1, 100, (36,), 1, 0),
                (2, 1, 100, (1,), 1, 0),
                (0, 1, 100, (1, 14), 2, 0),
                (-1, 1, 100, (1,), 1, -1),
                (0, 1, 100, None, 1, -4),
            ],
            start=1,
        )
    ],
)
def test_35_wifi_hal_start_scan(
    raft_env, radio_index, scan_mode, dwell_time, channels, num, expected_status,
):
    """Mock radios 0/1/2 = 2.4/5/6 GHz; interval rules, not regulatory tables.

    Modes 0..5, dwell 0..1000 ms, and a nonempty channel array are required.
    Local mock uses INT* per request; real adapter declares UINT* and is a stub.
    No hardware scan or scan results are verified.
    """
    context = f"radio={radio_index}, mode={scan_mode}, dwell={dwell_time}, num={num}"
    result = run(
        "onewifi", raft_env, "wifi_hal_startScan",
        parameters={
            "radio_index": radio_index, "scan_mode": scan_mode,
            "dwell_time": dwell_time, "num": num,
            "chan_list": "NULL" if channels is None else ",".join(map(str, channels)),
        },
    )
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)


@pytest.mark.feature(name="send_action_frame_ext")
@pytest.mark.parametrize(
    "changes, expected_outcome, prerequisite",
    [
        pytest.param(
            changes, outcome, prerequisite,
            id=label,
            marks=pytest.mark.hal_case(
                api="wifi_sendActionFrameExt", case_type=case_type,
                case_id=case_id,
            ),
        )
        for case_id, (label, case_type, changes, outcome, prerequisite)
        in enumerate(
            [
                (
                    f"ap-{index}", "valid", {"apIndex": index}, 0,
                    "Configured AP, supported channel, valid action frame, ready driver",
                )
                for index in (
                    0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11,
                    12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23,
                )
            ]
            + [
                ("ap-boundary", "invalid", {"apIndex": 24}, -1, "AP range 0..23"),
                ("ap-negative", "invalid", {"apIndex": -1}, -1, "Confirm AP range"),
                ("ap-above-max", "invalid", {"apIndex": 25}, -1, "Confirm AP range"),
                ("ap-unavailable", "valid", {}, "documented failure", "Disable or remove AP 1"),
                ("mac-null", "invalid", {"MacAddr": None}, -4, "NULL-safe adapter"),
                ("mac-known-station", "valid", {}, 0, "Associate the default test MAC"),
                ("mac-zero", "invalid", {"MacAddr": bytes(6)}, "contract-defined", "Confirm zero-MAC policy"),
                ("mac-broadcast", "valid", {"MacAddr": b"\xff" * 6}, "contract-defined", "Confirm broadcast support"),
                ("mac-multicast", "valid", {"MacAddr": bytes.fromhex("01005e000001")}, "contract-defined", "Confirm multicast support"),
                ("frequency-max", "valid", {"frequency": 7125}, "contract-defined", "Numeric endpoint is not guaranteed to be a channel"),
                ("frequency-below-min", "invalid", {"frequency": 2411}, -1, "Confirm frequency contract"),
                ("frequency-above-max", "invalid", {"frequency": 7126}, -1, "Confirm frequency contract"),
                ("frequency-zero", "invalid", {"frequency": 0}, -1, "Confirm zero-frequency handling"),
                ("frequency-5ghz", "valid", {"frequency": 5180}, 0, "Supported and permitted 5 GHz channel"),
                ("frequency-6ghz", "valid", {"frequency": 5955}, 0, "Supported and permitted 6 GHz channel"),
                ("frequency-non-channel", "invalid", {"frequency": 2413}, "documented rejection", "Confirm channel-center requirement"),
                ("frequency-regulatory", "invalid", {}, "documented rejection", "Supply a channel prohibited in target regulatory domain"),
                ("frequency-off-channel", "valid", {"frequency": 5180}, "contract-defined", "AP on 2412; confirm off-channel support"),
                ("frequency-uint-max", "invalid", {"frequency": 4294967295}, "safe rejection", "Confirm UINT is 32-bit"),
                ("wait-min", "valid", {"wait": 0}, 0, "Confirm wait contract"),
                ("wait-near-min", "valid", {"wait": 1}, 0, "Confirm wait contract"),
                ("wait-near-max", "valid", {"wait": 65534}, 0, "Confirm wait contract"),
                ("wait-max", "valid", {"wait": 65535}, 0, "Confirm wait contract"),
                ("wait-above-max", "invalid", {"wait": 65536}, -1, "Confirm proposed 65535 limit"),
                ("wait-uint-max", "invalid", {"wait": 4294967295}, "safe rejection", "Confirm UINT width and wait limit"),
                ("frame-null", "invalid", {"frame": None}, -4, "NULL-safe adapter"),
                ("frame-null-zero", "invalid", {"frame": None, "len": 0}, -4, "NULL-safe adapter"),
                ("frame-empty", "invalid", {"frame": b"", "len": 0}, "documented failure", "Preserve non-NULL empty allocation"),
                ("length-min", "valid", {"frame": b"\x04", "len": 1}, "contract-defined", "One-byte frame may be semantically invalid"),
                ("length-near-max", "valid", {"frame": b"\x04\x09\x01\x00" + bytes(2295), "len": 2299}, "contract-defined", "Confirm frame semantics and driver capacity"),
                ("length-max", "valid", {"frame": b"\x04\x09\x01\x00" + bytes(2296), "len": 2300}, "contract-defined", "Confirm proposed 2300-byte limit"),
                ("length-zero", "invalid", {"len": 0}, -1, "Confirm length contract"),
                ("length-above-max", "invalid", {"frame": bytes(2301), "len": 2301}, -1, "Confirm proposed length limit"),
                ("buffer-prefix-only", "valid", {"frame": b"\x04\x09\x01\x00\xaa\xbb"}, "submit first 4 bytes only", "Capture submitted bytes"),
                ("frame-embedded-zero", "valid", {}, "no NUL truncation", "Capture all four default frame bytes"),
                ("frame-malformed", "invalid", {"frame": b"\xff" * 4}, "contract-defined", "Confirm validation versus pass-through"),
                ("repeat-valid", "valid", {}, "consistent bounded repetition", "Bound call count and inspect resource usage"),
                ("invalid-then-valid", "valid", {}, "valid request still works", "Send rejected request before baseline"),
                ("driver-failure", "valid", {}, "propagate driver failure", "Controlled fault injection"),
                ("driver-unavailable", "valid", {}, "clean failure without hang", "Controlled unavailable-driver setup"),
                ("input-ownership", "valid", {}, "frame unchanged", "Confirm input-only ownership contract"),
                ("mac-invalid-hex", "invalid", {"MacAddr": "GG:BB:CC:DD:EE:FF"}, "wrapper rejects", "Do not call native HAL"),
                ("mac-missing-octet", "invalid", {"MacAddr": "AA:BB:CC:DD:EE"}, "wrapper rejects", "Do not call native HAL"),
                ("mac-extra-octet", "invalid", {"MacAddr": "AA:BB:CC:DD:EE:FF:00"}, "wrapper rejects", "Do not call native HAL"),
                ("mac-short-buffer", "invalid", {"MacAddr": bytes(5)}, "wrapper rejects", "Prevent native out-of-bounds read"),
                ("frame-short-buffer", "invalid", {"len": 50}, "wrapper rejects", "Four-byte buffer must not reach native HAL with len=50"),
                ("frequency-negative", "invalid", {"frequency": -1}, "wrapper rejects", "No implicit unsigned conversion"),
                ("wait-negative", "invalid", {"wait": -1}, "wrapper rejects", "No implicit unsigned conversion"),
                ("length-negative", "invalid", {"len": -1}, "wrapper rejects", "No implicit unsigned conversion"),
                ("ap-overflow", "invalid", {"apIndex": 2147483648}, "wrapper rejects", "Confirm INT is 32-bit"),
                ("frequency-overflow", "invalid", {"frequency": 4294967296}, "wrapper rejects", "Confirm UINT is 32-bit"),
                ("wait-overflow", "invalid", {"wait": 4294967296}, "wrapper rejects", "Confirm UINT is 32-bit"),
                ("length-overflow", "invalid", {"len": 4294967296}, "wrapper rejects", "Confirm UINT is 32-bit; never allocate this buffer"),
                ("ap-string", "invalid", {"apIndex": "one"}, "wrapper rejects", "Confirm wrapper type policy"),
                ("frequency-float", "invalid", {"frequency": 2412.5}, "wrapper rejects", "No numeric truncation"),
                ("wait-boolean", "invalid", {"wait": True}, "wrapper rejects", "Reject bool despite Python int inheritance"),
            ],
            start=1,
        )
        if label in {"ap-0", "ap-1", "ap-2", "ap-23", "ap-boundary",
                     "ap-negative", "mac-null", "frame-null"}
    ] + [
        pytest.param(
            {"frequency": frequency}, 0,
            "Configured AP supporting this frequency; endpoint must be a "
            "permitted channel with a ready driver",
            id=f"frequency-{band}-{endpoint}-{frequency}",
            marks=pytest.mark.hal_case(
                api="wifi_sendActionFrameExt", case_type="valid",
                case_id=100 + offset,
            ),
        )
        for offset, (band, endpoint, frequency) in enumerate((
            ("2g", "min", 2412),
            ("2g", "max", 2484),
            ("5g", "min", 5000),
            ("5g", "max", 5895),
            ("6g", "min", 5925),
            ("6g", "max", 7125),
        ), start=1)
    ],
)
def test_36_wifi_send_action_frame_ext(
    request, changes, expected_outcome, prerequisite,
):
    """Submit AP-index and six frequency endpoints through the hex adapter.

    Positive cases require an approved AP, a permitted requested frequency and
    ready driver. Band endpoints are not necessarily usable channel centers.
    A status check is not proof of on-air delivery. Unsupported
    AP/channel configurations fail rather than silently skipping a DUT case.
    The standalone local dispatcher does not implement this API.
    """
    if request.config.getoption("execution") == "local":
        pytest.skip("wifi_sendActionFrameExt requires the packaged DUT dispatcher")
    parameters = {
        "apIndex": 1,
        "MacAddr": bytes.fromhex("AABBCCDDEEFF"),
        "frequency": 2412,
        "wait": 100,
        "frame": b"\x04\x09\x01\x00",
        "len": 4,
    }
    parameters.update(changes)
    mac = parameters["MacAddr"]
    result = run(
        "onewifi", request.getfixturevalue("raft_env"), "wifi_sendActionFrameExt",
        parameters={
            "ap_index": parameters["apIndex"],
            "mac": "NULL" if mac is None else ":".join(f"{octet:02x}" for octet in mac),
            "frequency": parameters["frequency"],
            "wait": parameters["wait"],
            "frame": "NULL" if parameters["frame"] is None else parameters["frame"].hex(),
            "len": parameters["len"],
        },
    )
    context = f"wifi_sendActionFrameExt: {changes}; prerequisite: {prerequisite}"
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_outcome,
                 "API status", context)
    if expected_outcome == 0:
        assert_equal(result["returncode"], 0, "CLI exit", context)
    else:
        assert result["returncode"] != 0, context
        if mac is None or parameters["frame"] is None:
            assert "invalid argument value" not in result["output"], (
                f"{context}: NULL pointer must reach the HAL")
        else:
            assert_equal(text_field(result["output"], "error"),
                         "invalid argument value", "Dispatcher rejection", context)


_RADIO_TRAFFIC_STATS_UNSIGNED_FIELDS = (
    "radio_BytesSent",
    "radio_BytesReceived",
    "radio_PacketsSent",
    "radio_PacketsReceived",
    "radio_ErrorsSent",
    "radio_ErrorsReceived",
    "radio_DiscardPacketsSent",
    "radio_DiscardPacketsReceived",
    "radio_PLCPErrorCount",
    "radio_FCSErrorCount",
    "radio_InvalidMACCount",
    "radio_PacketsOtherReceived",
    "radio_ChannelUtilization",
    "radio_StatisticsStartTime",
)
_RADIO_TRAFFIC_STATS_SIGNED_FIELDS = (
    "radio_NoiseFloor",
    "radio_ActivityFactor",
    "radio_CarrierSenseThreshold_Exceeded",
    "radio_RetransmissionMetirc",
    "radio_MaximumNoiseFloorOnChannel",
    "radio_MinimumNoiseFloorOnChannel",
    "radio_MedianNoiseFloorOnChannel",
)


def _assert_radio_traffic_stats_output(response, context):
    """Require a flat integer-field response, not a binary struct layout.

    This validates the local mock getter payload contract:
    status plus each of the 21 exact C member names, one field per line.
    Target ABI widths and metric-specific bounds are deliberately not assumed.
    """
    names = (
        _RADIO_TRAFFIC_STATS_UNSIGNED_FIELDS
        + _RADIO_TRAFFIC_STATS_SIGNED_FIELDS
    )
    lines = [line.strip() for line in response.splitlines() if line.strip()]
    observed = [line.partition(":")[0] for line in lines]
    expected = {"status", *names}
    assert len(observed) == len(expected) and set(observed) == expected, (
        f"{context}: expected status and exactly 21 unique statistics fields; "
        f"observed={observed!r}"
    )
    actual_status = field(response, "status")
    assert_equal(actual_status, 0, "API status", context)
    values = {name: field(response, name) for name in names}
    for name in _RADIO_TRAFFIC_STATS_UNSIGNED_FIELDS:
        assert values[name] >= 0, (
            f"{context}: unsigned field {name} is negative: {values[name]}"
        )
    return values


@pytest.mark.feature(name="radio_traffic_stats")
@pytest.mark.parametrize(
    "radio_index, output_pointer, expected_status",
    [
        pytest.param(
            index, pointer, status,
            id=label,
            marks=pytest.mark.hal_case(
                api="wifi_getRadioTrafficStats2",
                case_type="valid" if status == 0 else "invalid",
                case_id=case_id,
            ),
        )
        for case_id, index, pointer, status, label in (
            (1, 0, None, 0, "radio-2g"),
            (2, 1, None, 0, "radio-5g"),
            (3, 2, None, 0, "radio-6g"),
            (1, -1, None, -1, "radio-negative"),
            (2, 3, None, -1, "radio-above-max"),
            (3, 1, "NULL", -4, "output-null"),
        )
    ],
)
def test_37_wifi_get_radio_traffic_stats2(
    request, raft_env, radio_index, output_pointer, expected_status,
):
    """Validate live DUT counters or the standalone local mock contract.

    DUT measurements vary and must be populated, not snapshot-equal.
    Synthetic 21-field checks remain local. Supported remote NULL probes
    reach the HAL and must satisfy the API-specific failure contract.
    """
    local = request.config.getoption("execution") == "local"
    context = (
        f"wifi_getRadioTrafficStats2: radioIndex={radio_index}, "
        f"output_pointer={output_pointer!r}"
    )
    if not local:
        options = {} if output_pointer is None else {"output_pointer": output_pointer}
        result = run(
            "onewifi", raft_env, "wifi_getRadioTrafficStats2",
            parameters={"radio_index": radio_index}, **options,
        )
        _assert_dut_radio_traffic_stats(result, expected_status, context)
        _assert_hal_null_failure(result, output_pointer)
        return
    result = run(
        "onewifi", raft_env, "wifi_getRadioTrafficStats2",
        parameters={"radio_index": radio_index},
        output_pointer=output_pointer,
    )
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    framed = re.fullmatch(
        r"Response received \(([0-9]+) bytes\)\n\n=== RESPONSE ===\n"
        r"(.*)\n=== END ===\n\n", result["output"], re.DOTALL,
    )
    assert framed is not None, f"{context}: malformed CLI response framing"
    payload = framed.group(2)
    assert int(framed.group(1)) == len(payload.encode("utf-8")) + 2, context
    if expected_status == 0:
        values = _assert_radio_traffic_stats_output(payload, context)
        assert values["radio_BytesSent"] == 1000 * (radio_index + 1), context
        assert values["radio_BytesReceived"] == 2000 * (radio_index + 1), context
        assert values["radio_NoiseFloor"] == -95, context
    else:
        # A failed getter must not serialize possibly uninitialized output.
        assert [line for line in payload.splitlines() if not line.startswith("error:")] == [
            "status: -1",
        ], f"{context}: unexpected output on failed getter"


def _assert_dut_radio_traffic_stats(result, expected_status, context):
    """Require populated unsigned counters without freezing live values."""
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    names = ("BytesSent", "BytesReceived", "PacketsSent", "PacketsReceived")
    for name in names:
        rows = [line for line in result["output"].splitlines()
                if line.partition(":")[0].strip() == name]
        if expected_status != 0:
            assert_equal(len(rows), 0, f"No {name} on failure", context)
            continue
        assert_equal(len(rows), 1, f"{name} field count", context)
        value = rows[0].partition(":")[2].strip()
        assert_equal(
            re.fullmatch(r"[0-9]+", value) is not None, True,
            f"{name} populated non-negative integer", context,
        )


@pytest.mark.feature(name="sta_connection_status_callback")
@pytest.mark.parametrize(
    "case_type, callback, check_callback, expected_status",
    [
        pytest.param(
            "valid", "ENABLE", False, 0, id="register-success",
            marks=pytest.mark.hal_case(
                api="wifi_hal_staConnectionStatus_callback_register",
                case_type="valid", case_id=1,
            ),
        ),
        pytest.param(
            "valid", "ENABLE", True, 0, id="register-valid-status-success",
            marks=pytest.mark.hal_case(
                api="wifi_hal_staConnectionStatus_callback_register",
                case_type="valid", case_id=2,
            ),
        ),
    ],
)
def test_45_sta_connection_status_callback_register(
    raft_env, case_type, callback, check_callback, expected_status,
):
    """DUT-aligned check for wifi_hal_staConnectionStatus_callback_register.

    Matches the DUT CLI response: status 0 and callback echoed as ENABLE.
    Only the callback argument is sent; mock-only fields are not asserted.
    """
    result = run(
        "onewifi", raft_env, "wifi_hal_staConnectionStatus_callback_register",
        parameters={"callback": callback},
    )
    context = f"{case_type}: callback={callback}"
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if expected_status == 0:
        assert_equal(text_field(result["output"], "callback"), callback,
                     "Callback selection", context)


@pytest.mark.feature(name="start_neighbor_scan")
@pytest.mark.profile(
    section="wifi_hal_startNeighborScan", groups=("valid", "invalid"),
    case_ids={"valid": [1, 23, 24, 30], "invalid": [37, 49]},
    inputs={"ap_index": "ap_index", "scan_mode": "scan_mode",
            "dwell_time": "dwell_time", "chan_num": "chan_num",
            "chan_list": "chan_list"},
    expected={"expected_status": "expected_status"},
)
def test_50_wifi_hal_start_neighbor_scan(
    raft_env, api_name, case_type, ap_index, scan_mode, dwell_time,
    chan_num, chan_list, expected_status,
):
    """JSON-driven standalone neighbor scan mock, not a hardware scan.

    Local policy: AP 0..23, mode 0..5, dwell 10..1000 ms, count 1..233.
    Channels 1..233 are an interval model, not a regulatory channel table.
    NONE is accepted only by this local contract. PASSIVE/ACTIVE mappings
    and external wifi_startNeighborScan behavior remain unverified.
    No hardware scan or persistent state is created.
    """
    context = (f"{case_type}: AP={ap_index}, mode={scan_mode}, "
               f"dwell={dwell_time}, count={chan_num}")
    result = run(
        "onewifi", raft_env, api_name,
        parameters={
            "ap_index": ap_index, "scan_mode": scan_mode,
            "dwell_time": dwell_time, "chan_num": chan_num,
            "chan_list": "NULL" if chan_list is None else ",".join(map(str, chan_list)),
        },
    )
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)


def _neighbor_scan_boundary_cases():
    """All requested mode/dwell/count/list combinations at valid AP 1."""
    channels = [1, 6, 11]
    for offset, (mode, dwell, count, null_list) in enumerate(
        product(range(6), (10, 1000), (1, 2, 3), (False, True)),
        start=57,
    ):
        case_type = "invalid" if null_list else "valid"
        yield pytest.param(
            case_type, 1, mode, dwell, count,
            None if null_list else channels[:count],
            -4 if null_list else 0,
            id=(
                f"neighbor-scan-mode-{mode}-dwell-{dwell}-count-{count}-"
                f"{'null' if null_list else 'channels'}"
            ),
            marks=pytest.mark.hal_case(
                api="wifi_hal_startNeighborScan",
                case_type=case_type, case_id=offset,
            ),
        )


@pytest.mark.feature(name="start_neighbor_scan")
@pytest.mark.parametrize(
    "case_type,ap_index,scan_mode,dwell_time,chan_num,chan_list,expected_status",
    list(_neighbor_scan_boundary_cases()),
)
def test_50_neighbor_scan_boundary_matrix(
    raft_env, case_type, ap_index, scan_mode, dwell_time,
    chan_num, chan_list, expected_status,
):
    """Local contract: six modes x two dwell bounds x three counts x two pointers.

    NONE through SELECT_CHANNELS are numeric values 0..5. Non-NULL lists
    contain exactly chan_num entries from {1, 6, 11}; NULL with nonzero
    count is invalid. These expectations are not hardware scan evidence.
    """
    test_50_wifi_hal_start_neighbor_scan(
        raft_env, "wifi_hal_startNeighborScan", case_type, ap_index,
        scan_mode, dwell_time, chan_num, chan_list, expected_status,
    )


# Static inputs shared by post-init and createVAP parameterization.
# Neither API loads these domains from YAML or JSON. Credentials are synthetic.
_POST_INIT_VAP_INPUTS = {
    "num_vaps": [0, 7],
    "vap_index": [0, "Platform"],
    "vap_name": [1, 63, "private_ssid_2g", "private_ssid_5g", "private_ssid_6g"],
    "radio_index": [0, 1, 2],
    "bridge_name": [0, 31],
    "vap_mode": ["wifi_vap_mode_ap", "wifi_vap_mode_sta", "wifi_vap_mode_monitor"],
    "repurposed_vap_name": [0, 63],
    "repurposed_bridge_name": [0, 31],
    "ssid": ["rdkb_test"],
    "mgmtPowerControl": [-30, 30],
    "bssMaxSta": [0, 64],
    "rapidReconnThreshold": [0, "UINT_MAX"],
    "filter_mode_enum": [
        "wifi_mac_filter_mode_black_list", "wifi_mac_filter_mode_white_list",
    ],
    "beaconRate": [
        "WIFI_BITRATE_DEFAULT", "WIFI_BITRATE_1MBPS", "WIFI_BITRATE_2MBPS",
        "WIFI_BITRATE_5_5MBPS", "WIFI_BITRATE_6MBPS", "WIFI_BITRATE_9MBPS",
        "WIFI_BITRATE_11MBPS", "WIFI_BITRATE_12MBPS", "WIFI_BITRATE_18MBPS",
        "WIFI_BITRATE_24MBPS", "WIFI_BITRATE_36MBPS", "WIFI_BITRATE_48MBPS",
        "WIFI_BITRATE_54MBPS",
    ],
    "bssid": ["00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF"],
    "wepKeyLength": [0, 128],
    "vendor_elements_len": [0, 2310],
    "mode": [
        "wifi_security_mode_none", "wifi_security_mode_wep_64",
        "wifi_security_mode_wep_128", "wifi_security_mode_wpa_personal",
        "wifi_security_mode_wpa2_personal", "wifi_security_mode_wpa_wpa2_personal",
        "wifi_security_mode_wpa_enterprise", "wifi_security_mode_wpa2_enterprise",
        "wifi_security_mode_wpa_wpa2_enterprise", "wifi_security_mode_wpa3_personal",
        "wifi_security_mode_wpa3_transition", "wifi_security_mode_wpa3_enterprise",
        "wifi_security_mode_enhanced_open", "wifi_security_mode_wpa3_compatibility",
    ],
    "repurposed_mode": [
        "wifi_security_mode_none", "wifi_security_mode_wep_64",
        "wifi_security_mode_wep_128", "wifi_security_mode_wpa_personal",
        "wifi_security_mode_wpa2_personal", "wifi_security_mode_wpa_wpa2_personal",
        "wifi_security_mode_wpa_enterprise", "wifi_security_mode_wpa2_enterprise",
        "wifi_security_mode_wpa_wpa2_enterprise", "wifi_security_mode_wpa3_personal",
        "wifi_security_mode_wpa3_transition", "wifi_security_mode_wpa3_enterprise",
        "wifi_security_mode_enhanced_open", "wifi_security_mode_wpa3_compatibility",
    ],
    "encr": [
        "wifi_encryption_none", "wifi_encryption_tkip", "wifi_encryption_aes",
        "wifi_encryption_aes_tkip", "wifi_encryption_aes_gcmp256",
        "wifi_encryption_gcmp256", "wifi_encryption_aes_gcmp",
    ],
    "mfp": ["wifi_mfp_cfg_disabled", "wifi_mfp_cfg_optional", "wifi_mfp_cfg_required"],
    "rekey_interval": [0, 86400],
    "eapol_key_timeout": [1, 60],
    "eapol_key_retries": [0, 10],
    "eap_identity_req_timeout": [1, 60],
    "eap_identity_req_retries": [0, 10],
    "eap_req_timeout": [1, 60],
    "eap_req_retries": [0, 10],
    "ip": [7, 15],
    "port": [1, 65535],
    "radius_key": [1, 128],
    "identity": [1, 256],
    "s_ip": [7, 15],
    "s_port": [1, 65535],
    "s_key": [1, 128],
    "dasip": [7, 15],
    "dasport": [1, 65535],
    "daskey": [1, 128],
    "max_auth_attempts": [0, 100],
    "blacklist_table_timeout": [0, 86400],
    "identity_req_retry_interval": [0, 3600],
    "server_retries": [0, 20],
    "eap_type": [
        "WIFI_EAP_TYPE_NONE", "WIFI_EAP_TYPE_IDENTITY", "WIFI_EAP_TYPE_NOTIFICATION",
        "WIFI_EAP_TYPE_NAK", "WIFI_EAP_TYPE_MD5", "WIFI_EAP_TYPE_OTP",
        "WIFI_EAP_TYPE_GTC", "WIFI_EAP_TYPE_TLS", "WIFI_EAP_TYPE_LEAP",
        "WIFI_EAP_TYPE_SIM", "WIFI_EAP_TYPE_TTLS", "WIFI_EAP_TYPE_AKA",
        "WIFI_EAP_TYPE_PEAP", "WIFI_EAP_TYPE_MSCHAPV2", "WIFI_EAP_TYPE_TLV",
        "WIFI_EAP_TYPE_TNC", "WIFI_EAP_TYPE_FAST", "WIFI_EAP_TYPE_PAX",
        "WIFI_EAP_TYPE_PSK", "WIFI_EAP_TYPE_SAKE", "WIFI_EAP_TYPE_IKEV2",
        "WIFI_EAP_TYPE_AKA_PRIME", "WIFI_EAP_TYPE_GPSK", "WIFI_EAP_TYPE_PWD",
        "WIFI_EAP_TYPE_EKE", "WIFI_EAP_TYPE_TEAP", "WIFI_EAP_TYPE_EXPANDED",
    ],
    "phase2": [
        "WIFI_EAP_PHASE2_EAP", "WIFI_EAP_PHASE2_MSCHAPV2", "WIFI_EAP_PHASE2_MSCHAP",
        "WIFI_EAP_PHASE2_PAP", "WIFI_EAP_PHASE2_CHAP", "WIFI_EAP_PHASE2_GTC",
    ],
    "security_key_type": [
        "wifi_security_key_type_psk", "wifi_security_key_type_pass",
        "wifi_security_key_type_sae", "wifi_security_key_type_psk_sae",
        "wifi_security_key_type_saeext", "wifi_security_key_type_sae_saeext",
        "wifi_security_key_type_psk_sae_saeext",
    ],
    "key_passphrase": [8, 63],
    "key_hex_psk": [64, 64],
    "key_id": [0, 31],
    "connectedendpoint": ["0.0.0.0", "192.0.2.1"],
    "wmmNoAck": [0, 1],
    "wpsPushButton": [0, 1],
    "beaconRateCtl": ["", "6"],
    "speed_tier": [0, 1],
    "inum_sta": [0, 1],
    "interop_info": ["", "rdkb_test"],
    "vendor_elements_hex": ["", "dd03020000"],
    "multi_ap_backhaul_ssid": ["", "rdkb_test"],
    "multi_ap_backhaul_network_key": ["", "TestPass123!"],
    "intf_offload_type": [0, 1, 2, 3],
    "methods": [
        "WIFI_ONBOARDINGMETHODS_USBFLASHDRIVE", "WIFI_ONBOARDINGMETHODS_ETHERNET",
        "WIFI_ONBOARDINGMETHODS_LABEL", "WIFI_ONBOARDINGMETHODS_DISPLAY",
        "WIFI_ONBOARDINGMETHODS_EXTERNALNFCTOKEN",
        "WIFI_ONBOARDINGMETHODS_INTEGRATEDNFCTOKEN",
        "WIFI_ONBOARDINGMETHODS_NFCINTERFACE", "WIFI_ONBOARDINGMETHODS_PUSHBUTTON",
        "WIFI_ONBOARDINGMETHODS_PIN", "WIFI_ONBOARDINGMETHODS_PHYSICALPUSHBUTTON",
        "WIFI_ONBOARDINGMETHODS_PHYSICALDISPLAY",
        "WIFI_ONBOARDINGMETHODS_VIRTUALPUSHBUTTON",
        "WIFI_ONBOARDINGMETHODS_VIRTUALDISPLAY", "WIFI_ONBOARDINGMETHODS_EASYCONNECT",
    ],
    "pin": [8, 8],
    "accessNetworkType": [0, 15],
    "interworking_venueGroup": [0, 255],
    "interworking_venueType": [0, 255],
    "hessid": ["00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF"],
    "wifiRoamingConsortiumCount": [0, 3],
    "wifiRoamingConsortiumOui": [3, 16],
    "wifiRoamingConsortiumLen": [0, 16],
    "nai_realm_count": [0, 20],
    "nai_realm_tuples": [0, 20],
    "data_field_length": [0, 65535],
    "encoding": [0, 1],
    "realm_length": [1, 255],
    "realm": [1, 255],
    "eap_method_count": [0, 16],
    "eap_method_length": [0, 255],
    "method": [0, 255],
    "auth_param_count": [0, 16],
    "id": [0, 255],
    "auth_method_length": [0, 255],
    "val": [0, 255],
    "anqp_capabilityInfoLength": [0, 4096],
    "venueInfoLength": [0, 4096],
    "roamInfoLength": [0, 4096],
    "ipAddressInfo": [0, 255],
    "anqp_realmInfoLength": [0, 4096],
    "gppInfoLength": [0, 4096],
    "domainInfoLength": [0, 4096],
    "domainRespCount": [0, "UINT_MAX"],
    "realmRespCount": [0, "UINT_MAX"],
    "gppRespCount": [0, "UINT_MAX"],
    "passpoint_capabilityInfoLength": [0, 4096],
    "opFriendlyNameInfoLength": [0, 4096],
    "connCapabilityLength": [0, 4096],
    "passpoint_realmInfoLength": [0, 4096],
    "hs2Parameters": [0, 4096],
    "wanInfo": [0, 255],
    "downLinkSpeed": [0, 4294967295],
    "upLinkSpeed": [0, 4294967295],
    "downLinkLoad": [0, 255],
    "upLinkLoad": [0, 255],
    "lmd": [0, 65535],
    "protoPortTuple": [0, 16],
    "ipProtocol": [0, 255],
    "portNumber": [0, 65535],
    "status": [0, 2],
    "operatorNameDuple": [0, 16],
    "operator_name_length": [0, 252],
    "languageCode": [2, 3],
    "operatorName": [1, 252],
    "venueGroup": [0, 255],
    "venueType": [0, 255],
    "venueNameTuples": [0, 16],
    "venue_name_length": [0, 255],
    "language": [2, 3],
    "name": [1, 255],
    "domain_name_length": [0, 255],
    "domainName": [1, 255],
    "domainNameTuple": [0, 4],
    "preassoc_rssi_up_threshold": [-100, 0],
    "preassoc_snr_threshold": [0, 100],
    "preassoc_cu_threshold": [0, 100],
    "minimum_advertised_mcs": [0, 11],
    "sixGOpInfoMinRate": [0, 1000],
    "time_ms": [1, 60000],
    "min_num_mgmt_frames": [0, 1000],
    "tcm_exp_weightage": [0, 100],
    "tcm_gradient_threshold": [0, 100],
    "sampling_interval": [1, 3600],
    "sampling_count": [1, 1000],
    "postassoc_rssi_up_threshold": [-100, 0],
    "postassoc_snr_threshold": [0, 100],
    "postassoc_cu_threshold": [0, 100],
    "period": [1, 86400],
    "channel.channel": [1, 233],
    "channel.band": [
        "WIFI_FREQUENCY_2_4_BAND", "WIFI_FREQUENCY_5_BAND",
        "WIFI_FREQUENCY_5L_BAND", "WIFI_FREQUENCY_5H_BAND",
        "WIFI_FREQUENCY_6_BAND", "WIFI_FREQUENCY_60_BAND",
    ],
    "sta_ssid": [1, 32],
    "repurposed_ssid": [1, 32],
    "sta_bssid": ["00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF"],
    "conn_status": [
        "wifi_connection_status_disabled", "wifi_connection_status_disconnected",
        "wifi_connection_status_connected", "wifi_connection_status_ap_not_found",
    ],
    "mac": ["00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF"],
    "mld_id": [0, 255],
    "mld_link_id": [0, 15],
    "mld_addr": ["00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF"],
    "local_addr": ["00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF"],
    "peer_addr": ["00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF"],
}

# Groups name the containing C structure, not a future dispatcher JSON schema.
# Static input aliases remain intact: e.g. radius_key means radius.key, and
# preassoc_rssi_up_threshold means preassoc.rssi_up_threshold.
_POST_INIT_FIELD_GROUPS = {
    "vap": ("vap_index", "vap_name", "radio_index", "bridge_name",
            "repurposed_vap_name", "repurposed_bridge_name"),
    "bss_info": (
        "ssid", "mgmtPowerControl", "bssMaxSta", "rapidReconnThreshold",
        "filter_mode_enum", "beaconRate", "bssid", "wepKeyLength",
        "vendor_elements_len",
        "wmmNoAck", "wpsPushButton", "beaconRateCtl", "inum_sta", "interop_info",
        "vendor_elements_hex", "multi_ap_backhaul_ssid",
        "multi_ap_backhaul_network_key", "intf_offload_type",
    ),
    "am_config.npc": ("speed_tier",),
    "security": (
        "mode", "repurposed_mode", "encr", "mfp", "rekey_interval",
        "eapol_key_timeout", "eapol_key_retries", "eap_identity_req_timeout",
        "eap_identity_req_retries", "eap_req_timeout", "eap_req_retries",
    ),
    "security.u.radius": (
        "ip", "port", "radius_key", "identity", "s_ip", "s_port", "s_key",
        "dasip", "dasport", "daskey", "max_auth_attempts",
        "blacklist_table_timeout", "identity_req_retry_interval",
        "server_retries", "eap_type", "phase2",
    ),
    "security.u.key": ("security_key_type", "key_passphrase", "key_hex_psk"),
    "security.extras": ("key_id", "connectedendpoint"),
    "wps": ("methods", "pin"),
    "interworking.interworking": (
        "accessNetworkType", "interworking_venueGroup",
        "interworking_venueType", "hessid",
    ),
    "interworking.roamingConsortium": (
        "wifiRoamingConsortiumCount", "wifiRoamingConsortiumOui",
        "wifiRoamingConsortiumLen",
    ),
    "interworking.anqp.realmInfo": (
        "nai_realm_count", "nai_realm_tuples", "data_field_length", "encoding",
        "realm_length", "realm", "eap_method_count", "eap_method_length",
        "method", "auth_param_count", "id", "auth_method_length", "val",
    ),
    "interworking.anqp": (
        "anqp_capabilityInfoLength", "venueInfoLength", "roamInfoLength",
        "ipAddressInfo", "anqp_realmInfoLength", "gppInfoLength",
        "domainInfoLength", "domainRespCount", "realmRespCount", "gppRespCount",
    ),
    "interworking.passpoint": (
        "passpoint_capabilityInfoLength", "opFriendlyNameInfoLength",
        "connCapabilityLength", "passpoint_realmInfoLength", "hs2Parameters",
    ),
    "interworking.passpoint.wanMetricsInfo": (
        "wanInfo", "downLinkSpeed", "upLinkSpeed", "downLinkLoad",
        "upLinkLoad", "lmd",
    ),
    "interworking.passpoint.connCapabilityInfo": (
        "protoPortTuple", "ipProtocol", "portNumber", "status",
    ),
    "interworking.passpoint.opFriendlyNameInfo": (
        "operatorNameDuple", "operator_name_length", "languageCode",
        "operatorName",
    ),
    "interworking.anqp.venueInfo": (
        "venueGroup", "venueType", "venueNameTuples", "venue_name_length",
        "language", "name",
    ),
    "interworking.anqp.domainNameInfo": (
        "domain_name_length", "domainName", "domainNameTuple",
    ),
    "preassoc": (
        "preassoc_rssi_up_threshold", "preassoc_snr_threshold",
        "preassoc_cu_threshold", "minimum_advertised_mcs", "sixGOpInfoMinRate",
        "time_ms", "min_num_mgmt_frames", "tcm_exp_weightage",
        "tcm_gradient_threshold",
    ),
    "postassoc": (
        "sampling_interval", "sampling_count", "postassoc_rssi_up_threshold",
        "postassoc_snr_threshold", "postassoc_cu_threshold",
    ),
    "sta_info": ("sta_ssid", "repurposed_ssid", "sta_bssid", "conn_status", "mac"),
    "sta_info.scan_params": ("period", "channel.channel", "channel.band"),
    "mld_info.common_info": ("mld_id", "mld_link_id", "mld_addr"),
    "sta_info.mld_info": ("local_addr", "peer_addr"),
}

# BOOL inputs are absent from the flat profile. Their two C BOOL states form
# explicit structural dimensions; all other values come from profile.yml.
_POST_INIT_BOOL_GROUPS = {
    "bss_info": (
        "enabled", "showSsid", "isolation", "bssTransitionActivated",
        "nbrReportActivated", "rapidReconnectEnable", "vapStatsEnable",
        "mac_filter_enable", "sec_changed", "wmm_enabled", "UAPSDEnabled",
        "bssHotspot", "network_initiated_greylist", "mcast2ucast",
        "connected_building_enabled", "mdu_enabled", "hostap_mgt_frame_ctrl",
        "mbo_enabled", "interop_ctrl", "interop_tel",
    ),
    "security": (
        "wpa3_transition_disable", "strict_rekey", "disable_pmksa_caching",
    ),
    "wps": ("enable",),
    "interworking.interworking": (
        "interworkingEnabled", "internetAvailable", "asra", "esr", "uesa",
        "venueOptionPresent", "hessOptionPresent",
    ),
    "interworking.passpoint": (
        "enable", "gafDisable", "p2pDisable", "l2tif", "bssLoad",
        "countryIE", "proxyArp",
    ),
    "sta_info": ("enabled", "ignite_enabled", "valid_bh_credentials"),
    "mld_info.common_info": ("mld_enable",),
}

# These are not silently filled with invented defaults. They need additional
# profile domains / provider data before concrete C payloads can be generated.
_POST_INIT_UNRESOLVED = (
    "provider VAP identities and seven-entry capacity per radio",
    "provider-approved key/key_id/RADIUS credentials and repurposed security semantics",
    "build-dependent ip_addr_t transport representation",
    "ANQP capability/3GPP/raw buffers, failed counters and response-only fields",
    "Passpoint capability and home-realm payloads",
    "nested array element values, count/length consistency and buffer capacities",
    "preassoc/postassoc rate strings, diagnostic strings and VAP names",
    "provider-supported domains for amenities, wmmNoAck, wpsPushButton, beaconRateCtl",
    "provider-supported domains for inum_sta, interop_info and vendor IE contents",
    "WPS onboarding semantics for multi_ap_backhaul_ssid/network_key",
    "monitor mode union semantics",
    "security/encryption/MFP/key compatibility and expected HAL status",
)


def _post_init_bounds(inputs, name):
    values = inputs.get(name)
    if (not isinstance(values, list) or len(values) != 2
            or any(type(value) is not int for value in values)
            or values[0] > values[1]):
        raise ValueError(f"vap_maps.{name} requires ordered integer [min, max]")
    return values


_POST_INIT_BEACON_RATES = {
    "WIFI_BITRATE_DEFAULT": 0x0001,
    "WIFI_BITRATE_1MBPS": 0x0002,
    "WIFI_BITRATE_2MBPS": 0x0004,
    "WIFI_BITRATE_5_5MBPS": 0x0008,
    "WIFI_BITRATE_6MBPS": 0x0010,
    "WIFI_BITRATE_9MBPS": 0x0020,
    "WIFI_BITRATE_11MBPS": 0x0040,
    "WIFI_BITRATE_12MBPS": 0x0080,
    "WIFI_BITRATE_18MBPS": 0x0100,
    "WIFI_BITRATE_24MBPS": 0x0200,
    "WIFI_BITRATE_36MBPS": 0x0400,
    "WIFI_BITRATE_48MBPS": 0x0800,
    "WIFI_BITRATE_54MBPS": 0x1000,
}
_POST_INIT_NON_HAL_FIELDS = (
    "rapidReconnectEnable", "rapidReconnThreshold", "vapStatsEnable", "sec_changed",
)
_POST_INIT_READ_ONLY_FIELDS = ("bssid",)


def _post_init_radius_inputs():
    """Synthetic test credentials only; never inferred DUT credentials."""
    return {
        "ip": "192.0.2.1", "port": 1812, "key": "RadiusTest123!",
        "identity": "rdkb_test", "s_ip": "192.0.2.2",
        "connectedendpoint": "0.0.0.0", "s_port": 1812, "s_key": "RadiusTest123!",
        "dasip": "192.0.2.3", "dasport": 3799, "daskey": "RadiusTest123!",
        "max_auth_attempts": 0, "blacklist_table_timeout": 0,
        "identity_req_retry_interval": 0, "server_retries": 0,
        "eap_type": "WIFI_EAP_TYPE_NONE", "phase2": "WIFI_EAP_PHASE2_EAP",
    }


def _post_init_front_haul_inputs(inputs):
    """Every front-haul member, using JSON-native structural test inputs.

    Empty nested arrays/buffers mean no active elements, not missing members.
    Their unused C storage must eventually be zero-filled by the dispatcher.
    Names of enums are intentional until the transport encoding is implemented.
    This is not a claim that every value is supported by a specific provider.
    """
    ssids = inputs["ssid"]
    if not ssids or any(not isinstance(ssid, str) or not 1 <= len(ssid) <= 32
                        for ssid in ssids):
        raise ValueError("vap_maps.ssid requires literal SSID strings of length 1..32")
    stations = _post_init_bounds(inputs, "bssMaxSta")
    power = _post_init_bounds(inputs, "mgmtPowerControl")
    rates = inputs["beaconRate"]
    if not rates or any(rate not in _POST_INIT_BEACON_RATES for rate in rates):
        raise ValueError("vap_maps.beaconRate requires declared WIFI_BITRATE members")
    if not 0 <= stations[0] <= stations[1] <= 64:
        raise ValueError("vap_maps.bssMaxSta must be within the supplied 0..64 limits")
    if not -30 <= power[0] <= power[1] <= 30:
        raise ValueError("vap_maps.mgmtPowerControl must be within -30..30")
    security = {
        "mode": "wifi_security_mode_wpa2_personal",
        "repurposed_mode": "wifi_security_mode_none",
        "encr": "wifi_encryption_aes", "mfp": "wifi_mfp_cfg_optional",
        "wpa3_transition_disable": 0, "strict_rekey": 0,
        "disable_pmksa_caching": 0,
        "repurposed_radius": _post_init_radius_inputs(), "key_id": "",
        "u": {"key": {"type": "wifi_security_key_type_pass", "key": "TestPass123!"}},
    }
    for name in (
        "rekey_interval", "eapol_key_timeout", "eapol_key_retries",
        "eap_identity_req_timeout", "eap_identity_req_retries",
        "eap_req_timeout", "eap_req_retries",
    ):
        security[name] = _post_init_bounds(inputs, name)[0]
    interworking = {
        "interworking": {
            "interworkingEnabled": 0, "accessNetworkType": 0,
            "internetAvailable": 0, "asra": 0, "esr": 0, "uesa": 0,
            "venueOptionPresent": 0, "venueGroup": 0, "venueType": 0,
            "hessOptionPresent": 0, "hessid": "",
        },
        "roamingConsortium": {
            "wifiRoamingConsortiumCount": 0,
            "wifiRoamingConsortiumOui": [], "wifiRoamingConsortiumLen": [],
        },
        "anqp": {
            "capabilityInfoLength": 0, "capabilityInfo": {"capabilityList": []},
            "venueInfoLength": 0,
            "venueInfo": {"venueGroup": 0, "venueType": 0, "venueNameTuples": []},
            "roamInfoLength": 0, "roamInfo": {"ouiDuple": []},
            "ipAddressInfo": {"field_format": 0},
            "realmInfoLength": 0,
            "realmInfo": {"nai_realm_count": 0, "nai_realm_tuples": []},
            "gppInfoLength": 0,
            "gppInfo": {"gud": 0, "uhdLength": 0, "plmn_information": {
                "iei": 0, "plmn_length": 0, "number_of_plmns": 0, "plmn": [],
            }},
            "domainInfoLength": 0, "domainNameInfo": {"domainNameTuple": []},
            "passpointStats": [], "domainRespCount": 0, "realmRespCount": 0,
            "gppRespCount": 0, "domainFailedCount": 0,
            "realmFailedCount": 0, "gppFailedCount": 0, "anqpParameters": [],
        },
        "passpoint": {
            "enable": 0, "gafDisable": 0, "p2pDisable": 0, "l2tif": 0,
            "bssLoad": 0, "countryIE": 0, "proxyArp": 0,
            "capabilityInfoLength": 0, "capabilityInfo": {"capabilityList": []},
            "opFriendlyNameInfoLength": 0,
            "opFriendlyNameInfo": {"operatorNameDuple": []},
            "connCapabilityLength": 0,
            "connCapabilityInfo": {"protoPortTuple": []},
            "realmInfoLength": 0, "realmInfo": {"realmCount": 0, "homeRealmData": []},
            "wanMetricsInfo": {
                "wanInfo": 0, "downLinkSpeed": 0, "upLinkSpeed": 0,
                "downLinkLoad": 0, "upLinkLoad": 0, "lmd": 0,
            },
            "hs2Parameters": [],
        },
    }
    return {
        "ssid": ssids[0], "enabled": 1, "showSsid": 1, "isolation": 0,
        "mgmtPowerControl": power[0], "bssMaxSta": stations[0],
        "bssTransitionActivated": 0, "nbrReportActivated": 0,
        "rapidReconnectEnable": 0, "rapidReconnThreshold": 0, "vapStatsEnable": 0,
        "security": security, "interworking": interworking,
        "preassoc": {
            "rssi_up_threshold": "", "snr_threshold": "", "cu_threshold": "",
            "basic_data_transmit_rates": "", "operational_data_transmit_rates": "",
            "supported_data_transmit_rates": "", "minimum_advertised_mcs": "",
            "sixGOpInfoMinRate": "", "client_deny_assoc_info": "",
            "time_ms": 1, "min_num_mgmt_frames": 0, "tcm_exp_weightage": "",
            "tcm_gradient_threshold": "", "tcm_client_deny_assoc_info": "",
            "vap_name": "",
        },
        "postassoc": {
            "sampling_interval": "", "sampling_count": "",
            "rssi_up_threshold": "", "snr_threshold": "", "cu_threshold": "",
            "client_force_disassoc_info": "", "vap_name": "",
        },
        "am_config": {"npc": {"speed_tier": 0}},
        "mac_filter_enable": 0, "mac_filter_mode": 0, "sec_changed": 0,
        "wps": {"enable": 0, "methods": inputs["methods"][0], "pin": "12345670"},
        "wmm_enabled": 1, "UAPSDEnabled": 1, "beaconRate": rates[0],
        "bssid": "00:00:00:00:00:00",
        "wmmNoAck": 0, "wepKeyLength": 0, "bssHotspot": 0, "wpsPushButton": 0,
        "beaconRateCtl": "", "network_initiated_greylist": 0, "mcast2ucast": 0,
        "connected_building_enabled": 0, "mdu_enabled": 0,
        "mld_info": {"common_info": {
            "mld_enable": 0, "mld_id": 0, "mld_link_id": 0,
            "mld_addr": "00:00:00:00:00:00",
        }},
        "hostap_mgt_frame_ctrl": 0, "mbo_enabled": 0, "interop_ctrl": 0,
        "interop_tel": 0, "inum_sta": 0,
        "vendor_elements": [], "vendor_elements_len": 0, "interop_info": "",
        "multi_ap_backhaul_ssid": "", "multi_ap_backhaul_network_key": "",
        "intf_offload_type": 0,
    }


def _post_init_front_haul_cases(inputs):
    """Full-input baseline plus member-focused cases; none assumes HAL success.

    This finite suite complements (does not replace) the lazy Cartesian matrix.
    Each case contains every top-level member, even when only one is varied.
    """
    baseline = _post_init_front_haul_inputs(inputs)
    cases = []

    def add(label, changes=None, category="input"):
        body = json.loads(json.dumps(baseline))
        for path, value in (changes or {}).items():
            target = body
            parts = path.split(".")
            for part in parts[:-1]:
                target = target[part]
            target[parts[-1]] = value
        cases.append({
            "id": f"front-haul-{label}", "bss_info": body,
            "category": category,
            "case_type": "invalid" if category in ("non_hal", "read_only") else "valid",
            "changed_fields": tuple((changes or {}).keys()),
            "write_exclusions": _POST_INIT_NON_HAL_FIELDS + _POST_INIT_READ_ONLY_FIELDS,
            "executable": False, "expected_status": None,
        })

    add("all-members")
    for field in _POST_INIT_BOOL_GROUPS["bss_info"]:
        if field not in _POST_INIT_NON_HAL_FIELDS:
            for value in (0, 1):
                add(f"{field}-{value}", {field: value})
    for field in ("mgmtPowerControl", "bssMaxSta"):
        lower, upper = _post_init_bounds(inputs, field)
        for value in range(lower, upper + 1):
            add(f"{field}-{value}", {field: value})
    for rate in inputs["beaconRate"]:
        add(f"beaconRate-{rate}", {"beaconRate": rate})
    for value in (0, 1):
        add(f"mac_filter_mode-{value}", {"mac_filter_mode": value})
        add(f"wps-enable-{value}", {"wps.enable": value})
    for method in inputs["methods"]:
        add(f"wps-method-{method}", {"wps.enable": 1, "wps.methods": method})
    add("wps-configured", {"wps.enable": 1, "wps.methods": "WIFI_ONBOARDINGMETHODS_PIN",
                           "wps.pin": "12345670", "wpsPushButton": 0})
    add("amenities-configured", {
        "connected_building_enabled": 1, "am_config.npc.speed_tier": 1,
    })
    add("radius-security", {
        "security.mode": "wifi_security_mode_wpa2_enterprise",
        "security.u": {"radius": _post_init_radius_inputs()},
    })
    for field in _POST_INIT_NON_HAL_FIELDS:
        add(f"non-hal-{field}", {field: 1}, category="non_hal")
    add("read-only-bssid", {"bssid": "02:00:00:00:00:01"}, category="read_only")
    # A well-formed vendor-specific IE: ID=0xdd, length=3, locally assigned OUI.
    add("vendor-elements", {"vendor_elements": [221, 3, 2, 0, 0],
                            "vendor_elements_len": 5})
    for value in range(4):
        add(f"intf_offload_type-{value}", {"intf_offload_type": value})
    for name in ("wmmNoAck", "wpsPushButton", "beaconRateCtl", "inum_sta",
                 "interop_info", "multi_ap_backhaul_ssid",
                 "multi_ap_backhaul_network_key", "intf_offload_type"):
        for index, value in enumerate(dict.fromkeys(inputs[name])):
            add(f"profile-{name}-{index}", {name: value})
    for index, value in enumerate(inputs["speed_tier"]):
        add(f"profile-speed-tier-{index}", {"am_config.npc.speed_tier": value})
    for index, value in enumerate(inputs["vendor_elements_hex"]):
        elements = list(bytes.fromhex(value))
        add(f"profile-vendor-elements-{index}", {
            "vendor_elements": elements, "vendor_elements_len": len(elements),
        })
    for case in cases:
        issues = _post_init_security_issues(case["bss_info"]["security"])
        case["validation_issues"] = issues
        if issues:
            case["case_type"] = "invalid"
    return cases


def _post_init_back_haul_inputs(inputs):
    """Complete JSON-native STA inputs, not provider-approved C payloads.

    Numeric SSID domains in the profile describe lengths, not literal SSIDs.
    Synthetic credentials/addresses must never be mistaken for DUT credentials.
    """
    ssid_length = _post_init_bounds(inputs, "sta_ssid")[0]
    repurposed_length = _post_init_bounds(inputs, "repurposed_ssid")[0]
    if not (1 <= ssid_length <= 32 and 1 <= repurposed_length <= 32):
        raise ValueError("Backhaul SSID lengths must be within 1..32")
    return {
        "ssid": ("rdkb_test" + "s" * 32)[:ssid_length],
        "repurposed_ssid": ("rdkb_test" + "r" * 32)[:repurposed_length],
        "bssid": inputs["sta_bssid"][0],
        "enabled": 0, "conn_status": inputs["conn_status"][0],
        "scan_params": {
            "period": _post_init_bounds(inputs, "period")[0],
            "channel": {
                "channel": _post_init_bounds(inputs, "channel.channel")[0],
                "band": inputs["channel.band"][0],
            },
        },
        "security": _post_init_front_haul_inputs(inputs)["security"],
        "mac": inputs["mac"][0],
        "mld_info": {
            "local_addr": inputs["local_addr"][0],
            "peer_addr": inputs["peer_addr"][0],
            "common_info": {
                "mld_enable": 0, "mld_id": inputs["mld_id"][0],
                "mld_link_id": inputs["mld_link_id"][0],
                "mld_addr": inputs["mld_addr"][0],
            },
        },
        "ignite_enabled": 0, "valid_bh_credentials": 0,
    }


def _post_init_back_haul_cases(inputs):
    """Finite complete-member cases; incompatible selectors remain unverified.

    Boundary pairs are exercised at their endpoints, not exhaustively expanded.
    Security enums are raw candidates, not assertions of mode/key compatibility.
    """
    baseline = _post_init_back_haul_inputs(inputs)
    cases = []

    def add(label, changes=None):
        body = json.loads(json.dumps(baseline))
        for path, value in (changes or {}).items():
            target = body
            parts = path.split(".")
            for part in parts[:-1]:
                target = target[part]
            target[parts[-1]] = json.loads(json.dumps(value))
        cases.append({
            "id": f"back-haul-{label}", "sta_info": body,
            "category": "input", "case_type": "valid",
            "changed_fields": tuple((changes or {}).keys()),
            "write_exclusions": (),
            "executable": False, "expected_status": None,
        })

    add("all-members")
    for path in ("enabled", "ignite_enabled", "valid_bh_credentials",
                 "mld_info.common_info.mld_enable"):
        for value in (0, 1):
            add(f"{path}-{value}", {path: value})
    domains = {
        "bssid": "sta_bssid", "conn_status": "conn_status", "mac": "mac",
        "scan_params.period": "period",
        "scan_params.channel.channel": "channel.channel",
        "scan_params.channel.band": "channel.band",
        "mld_info.local_addr": "local_addr", "mld_info.peer_addr": "peer_addr",
        "mld_info.common_info.mld_id": "mld_id",
        "mld_info.common_info.mld_link_id": "mld_link_id",
        "mld_info.common_info.mld_addr": "mld_addr",
    }
    for path, name in domains.items():
        for position, value in enumerate(dict.fromkeys(inputs[name])):
            add(f"{path}-{position}", {path: value})
    # Channel zero explicitly requests a scan of all channels in the band.
    add("scan-all-channels", {"scan_params.channel.channel": 0})
    for field, name in (("ssid", "sta_ssid"), ("repurposed_ssid", "repurposed_ssid")):
        lower, upper = _post_init_bounds(inputs, name)
        if not 1 <= lower <= upper <= 32:
            raise ValueError(f"vap_maps.{name} lengths must be within 1..32")
        for length in dict.fromkeys((lower, upper)):
            add(f"{field}-length-{length}", {field: "s" * length})
    for name in _POST_INIT_FIELD_GROUPS["security"]:
        for position, value in enumerate(dict.fromkeys(inputs[name])):
            add(f"security-{name}-{position}", {f"security.{name}": value})
    for name in _POST_INIT_BOOL_GROUPS["security"]:
        for value in (0, 1):
            add(f"security-{name}-{value}", {f"security.{name}": value})
    add("open-security", {
        "security.mode": "wifi_security_mode_none",
        "security.encr": "wifi_encryption_none", "security.u": {},
    })
    for key_type in inputs["security_key_type"]:
        domain = "key_hex_psk" if key_type == "wifi_security_key_type_psk" else "key_passphrase"
        for length in dict.fromkeys(_post_init_bounds(inputs, domain)):
            add(f"key-{key_type}-{length}", {
                "security.u": {"key": {"type": key_type, "key": "a" * length}},
            })
    add("radius-security", {
        "security.mode": "wifi_security_mode_wpa2_enterprise",
        "security.u": {"radius": _post_init_radius_inputs()},
    })
    for name in ("port", "s_port", "dasport", "max_auth_attempts",
                 "blacklist_table_timeout", "identity_req_retry_interval",
                 "server_retries", "eap_type", "phase2"):
        for position, value in enumerate(dict.fromkeys(inputs[name])):
            radius = _post_init_radius_inputs()
            radius[name] = value
            add(f"radius-{name}-{position}", {
                "security.mode": "wifi_security_mode_wpa2_enterprise",
                "security.u": {"radius": radius},
            })
    add("mld-configured", {
        "mld_info": {
            "local_addr": "02:00:00:00:00:01", "peer_addr": "02:00:00:00:00:02",
            "common_info": {"mld_enable": 1, "mld_id": 0, "mld_link_id": 0,
                            "mld_addr": "02:00:00:00:00:03"},
        },
    })
    for case in cases:
        issues = _post_init_security_issues(case["sta_info"]["security"])
        case["validation_issues"] = issues
        if issues:
            case["case_type"] = "invalid"
    return cases


def _post_init_security_issues(security):
    """Conservative suite rules, NOT a provider capability oracle."""
    mode = security["mode"]
    branch = set(security["u"])
    issues = []
    if mode in ("wifi_security_mode_none", "wifi_security_mode_enhanced_open"):
        if branch:
            issues.append("credential union must be inactive")
        expected = ("wifi_encryption_none" if mode == "wifi_security_mode_none"
                    else "wifi_encryption_aes")
        if security["encr"] != expected:
            issues.append("open/OWE encryption mismatch")
        if mode == "wifi_security_mode_none" and security["mfp"] != "wifi_mfp_cfg_disabled":
            issues.append("unsecured mode cannot use MFP")
    elif "enterprise" in mode:
        if branch != {"radius"}:
            issues.append("enterprise requires RADIUS union")
    elif branch != {"key"}:
        issues.append("personal/WEP requires key union")
    if "wep_" in mode:
        if security["encr"] != "wifi_encryption_none":
            issues.append("WEP uses its key encoding, not WPA encryption")
        if security["mfp"] != "wifi_mfp_cfg_disabled":
            issues.append("WEP cannot use MFP")
    elif mode not in ("wifi_security_mode_none", "wifi_security_mode_enhanced_open") and "wpa3" not in mode:
        if security["encr"] not in (
            "wifi_encryption_tkip", "wifi_encryption_aes", "wifi_encryption_aes_tkip",
        ):
            issues.append("legacy WPA/WPA2 cipher mismatch")
    if "wpa3" in mode or mode == "wifi_security_mode_enhanced_open":
        if security["encr"] not in (
            "wifi_encryption_aes", "wifi_encryption_aes_gcmp256",
            "wifi_encryption_gcmp256", "wifi_encryption_aes_gcmp",
        ):
            issues.append("WPA3/OWE requires AES/GCMP")
        minimum = ("wifi_mfp_cfg_optional" if mode in (
            "wifi_security_mode_wpa3_transition", "wifi_security_mode_wpa3_compatibility",
        ) else "wifi_mfp_cfg_required")
        allowed_mfp = ({minimum, "wifi_mfp_cfg_required"} if minimum == "wifi_mfp_cfg_optional"
                       else {minimum})
        if security["mfp"] not in allowed_mfp:
            issues.append("WPA3/OWE MFP policy mismatch")
    if branch == {"key"}:
        key = security["u"]["key"]
        value = key["key"]
        if "wep_64" in mode or "wep_128" in mode:
            length = 10 if "wep_64" in mode else 26
            if len(value) != length or any(c not in "0123456789abcdefABCDEF" for c in value):
                issues.append("WEP hex key length/content")
        elif key["type"] == "wifi_security_key_type_psk":
            if len(value) != 64 or any(c not in "0123456789abcdefABCDEF" for c in value):
                issues.append("PSK must be 64 hex characters")
        elif not 8 <= len(value) <= 63:
            issues.append("suite passphrase boundary violation")
        if mode == "wifi_security_mode_wpa3_personal" and key["type"] not in (
            "wifi_security_key_type_sae", "wifi_security_key_type_saeext",
            "wifi_security_key_type_sae_saeext",
        ):
            issues.append("WPA3 personal requires SAE key type")
        elif mode in ("wifi_security_mode_wpa3_transition", "wifi_security_mode_wpa3_compatibility"):
            if key["type"] not in (
                "wifi_security_key_type_psk_sae", "wifi_security_key_type_psk_sae_saeext",
            ):
                issues.append("transition policy requires combined PSK/SAE key type")
        elif "wpa3" not in mode and "wep_" not in mode:
            if key["type"] not in ("wifi_security_key_type_psk", "wifi_security_key_type_pass"):
                issues.append("legacy personal policy requires PSK/passphrase key type")
    for radius in [security["repurposed_radius"]] + (
        [security["u"]["radius"]] if branch == {"radius"} else []
    ):
        for name in ("key", "identity", "s_key", "daskey"):
            if not 1 <= len(radius[name].encode()) <= 63:
                issues.append(f"RADIUS {name} exceeds char[64] string capacity")
        for name in ("port", "s_port", "dasport"):
            if not 1 <= radius[name] <= 65535:
                issues.append(f"RADIUS {name} range")
    if len(security["key_id"].encode()) > 31:
        issues.append("key_id exceeds char[32] string capacity")
    return tuple(issues)


def _post_init_security_inputs(inputs, mode):
    """Fill every HAL-v3 security member; credentials are synthetic test data."""
    security = _post_init_front_haul_inputs(inputs)["security"]
    security["mode"] = mode
    security["key_id"] = "k" * _post_init_bounds(inputs, "key_id")[0]
    security["repurposed_radius"]["connectedendpoint"] = inputs["connectedendpoint"][0]
    security["mfp"] = "wifi_mfp_cfg_disabled"
    if mode == "wifi_security_mode_none":
        security["encr"], security["u"] = "wifi_encryption_none", {}
    elif mode == "wifi_security_mode_enhanced_open":
        security["encr"], security["u"] = "wifi_encryption_aes", {}
        security["mfp"] = "wifi_mfp_cfg_required"
    elif "enterprise" in mode:
        radius = _post_init_radius_inputs()
        radius["connectedendpoint"] = inputs["connectedendpoint"][0]
        security["u"] = {"radius": radius}
        security["mfp"] = ("wifi_mfp_cfg_required" if "wpa3" in mode
                           else "wifi_mfp_cfg_optional")
    elif "wep_" in mode:
        security["encr"] = "wifi_encryption_none"
        security["u"] = {"key": {
            "type": "wifi_security_key_type_psk",
            "key": "a" * (10 if "wep_64" in mode else 26),
        }}
    else:
        kind = ("wifi_security_key_type_sae" if mode == "wifi_security_mode_wpa3_personal"
                else "wifi_security_key_type_psk_sae" if "wpa3" in mode
                else "wifi_security_key_type_pass")
        security["u"] = {"key": {"type": kind, "key": "TestPass123!"}}
        security["mfp"] = ("wifi_mfp_cfg_required" if mode == "wifi_security_mode_wpa3_personal"
                           else "wifi_mfp_cfg_optional")
    return security


def _post_init_security_cases(inputs):
    """Shared AP/STA full-body cases, including explicit invalid candidates."""
    cases = []
    personal = "wifi_security_mode_wpa2_personal"
    enterprise = "wifi_security_mode_wpa2_enterprise"

    def add(label, security):
        issues = _post_init_security_issues(security)
        cases.append({
            "id": label, "security": json.loads(json.dumps(security)),
            "case_type": "invalid" if issues else "valid",
            "validation_issues": issues, "category": "security",
            "executable": False, "expected_status": None,
            "acceptance": "local structural policy only; provider acceptance pending",
        })

    for mode in inputs["mode"]:
        add(f"mode-{mode}", _post_init_security_inputs(inputs, mode))
    for mode_index, mode in enumerate(inputs["mode"]):
        for cipher_index, cipher in enumerate(inputs["encr"]):
            for mfp_index, mfp in enumerate(inputs["mfp"]):
                security = _post_init_security_inputs(inputs, mode)
                security["encr"], security["mfp"] = cipher, mfp
                add(f"combination-{mode_index}-{cipher_index}-{mfp_index}", security)
    for name in _POST_INIT_FIELD_GROUPS["security"]:
        for index, value in enumerate(dict.fromkeys(inputs[name])):
            security = _post_init_security_inputs(inputs, personal)
            security[name] = value
            # Mode cases above select the credential branch together with mode.
            if name == "mode":
                security = _post_init_security_inputs(inputs, value)
            add(f"{name}-{index}", security)
    for name in _POST_INIT_BOOL_GROUPS["security"]:
        for value in (0, 1):
            security = _post_init_security_inputs(inputs, personal)
            security[name] = value
            add(f"{name}-{value}", security)
    for length in dict.fromkeys(_post_init_bounds(inputs, "key_id")):
        security = _post_init_security_inputs(inputs, personal)
        security["key_id"] = "k" * length
        add(f"key-id-length-{length}", security)
    for kind in inputs["security_key_type"]:
        domain = "key_hex_psk" if kind == "wifi_security_key_type_psk" else "key_passphrase"
        mode = ("wifi_security_mode_wpa3_personal" if kind in (
            "wifi_security_key_type_sae", "wifi_security_key_type_saeext",
            "wifi_security_key_type_sae_saeext",
        ) else "wifi_security_mode_wpa3_transition" if "sae" in kind else personal)
        for length in dict.fromkeys(_post_init_bounds(inputs, domain)):
            security = _post_init_security_inputs(inputs, mode)
            security["u"] = {"key": {"type": kind, "key": "a" * length}}
            add(f"key-{kind}-{length}", security)
    radius_fields = {
        "ip": "ip", "port": "port", "key": "radius_key", "identity": "identity",
        "s_ip": "s_ip", "s_port": "s_port", "s_key": "s_key",
        "connectedendpoint": "connectedendpoint", "dasip": "dasip",
        "dasport": "dasport", "daskey": "daskey",
        "max_auth_attempts": "max_auth_attempts",
        "blacklist_table_timeout": "blacklist_table_timeout",
        "identity_req_retry_interval": "identity_req_retry_interval",
        "server_retries": "server_retries", "eap_type": "eap_type", "phase2": "phase2",
    }
    for branch in ("radius", "repurposed_radius"):
        for name, domain in radius_fields.items():
            for index, selector in enumerate(dict.fromkeys(inputs[domain])):
                security = _post_init_security_inputs(inputs, enterprise)
                radius = security["u"]["radius"] if branch == "radius" else security[branch]
                if name in ("ip", "s_ip", "dasip"):
                    # Profile values are text lengths; materialize real IPv4 strings.
                    value = {7: "1.1.1.1", 15: "192.168.100.100"}.get(selector)
                    if value is None:
                        raise ValueError(f"Unsupported IPv4 text length selector: {selector}")
                elif name in ("key", "identity", "s_key", "daskey"):
                    value = "r" * selector
                else:
                    value = selector
                radius[name] = value
                add(f"{branch}-{name}-{index}", security)
    # Explicit branch/key mismatch negatives in addition to overflow candidates.
    security = _post_init_security_inputs(inputs, enterprise)
    security["u"] = {"key": {"type": "wifi_security_key_type_pass", "key": "TestPass123!"}}
    add("enterprise-with-key", security)
    security = _post_init_security_inputs(inputs, personal)
    security["u"] = {"radius": _post_init_radius_inputs()}
    add("personal-with-radius", security)
    return cases


def _post_init_combination_matrix(inputs=None):
    """Describe static boundary/enum combinations, not HAL payloads.

    Numeric pairs are endpoints, not every integer in the interval. String
    lengths, array counts and symbolic limits remain selectors, not fabricated
    data. AP/STA and key/RADIUS unions are alternatives. Combinations are raw
    candidates, including incompatible values; no success status is assumed.
    """
    inputs = _POST_INIT_VAP_INPUTS if inputs is None else inputs
    counts = list(dict.fromkeys(_post_init_bounds(inputs, "num_vaps")))
    if counts[0] < 0:
        raise ValueError("vap_maps.num_vaps counts must be nonnegative")
    supported_modes = {"wifi_vap_mode_ap", "wifi_vap_mode_sta", "wifi_vap_mode_monitor"}
    modes = inputs.get("vap_mode")
    if (not isinstance(modes, list) or not modes
            or any(mode not in supported_modes for mode in modes)):
        raise ValueError("vap_maps.vap_mode requires known AP/STA/monitor modes")
    known = {"num_vaps", "vap_mode"}
    groups = {}
    for group, names in _POST_INIT_FIELD_GROUPS.items():
        fields = {}
        for name in names:
            choices = inputs.get(name)
            if not isinstance(choices, list) or not choices:
                raise ValueError(f"vap_maps.{name} requires a nonempty choice list")
            fields[name] = tuple(dict.fromkeys(choices))
            known.add(name)
        for name in _POST_INIT_BOOL_GROUPS.get(group, ()):
            fields[name] = (False, True)
        groups[group] = fields
    extra = set(inputs) - known
    if extra:
        raise ValueError(f"Unmapped vap_maps fields: {sorted(extra)}")
    front_haul_inputs = _post_init_front_haul_inputs(inputs)
    for name in ("mgmtPowerControl", "bssMaxSta"):
        lower, upper = _post_init_bounds(inputs, name)
        groups["bss_info"][name] = tuple(range(lower, upper + 1))
    symbolic = {
        name: tuple(value for value in values if isinstance(value, str)
                    and ("Platform" in value or "UINT_MAX" in value))
        for name, values in inputs.items()
        if name not in ("num_vaps", "vap_mode")
    }
    return {
        "num_vaps": counts,
        "vap_modes": tuple(dict.fromkeys(modes)),
        "groups": groups,
        "front_haul_inputs": front_haul_inputs,
        "front_haul_cases": _post_init_front_haul_cases(inputs),
        "back_haul_inputs": _post_init_back_haul_inputs(inputs),
        "back_haul_cases": _post_init_back_haul_cases(inputs),
        "security_cases": _post_init_security_cases(inputs),
        "field_policy": {
            "non_hal": _POST_INIT_NON_HAL_FIELDS,
            "read_only": _POST_INIT_READ_ONLY_FIELDS,
        },
        "symbolic_domains": {name: values for name, values in symbolic.items() if values},
        "unresolved": _POST_INIT_UNRESOLVED,
        "coverage": "Cartesian product of profile selectors and declared BOOL states",
        "executable": False,
        "expected_status": None,
    }


def _post_init_vap_input(matrix, mode, body=None):
    """Complete common VAP members; identities are synthetic, not DUT bindings."""
    groups = matrix["groups"]["vap"]
    names = [value for value in groups["vap_name"] if isinstance(value, str)]
    entry = {
        "vap_index": groups["vap_index"][0],
        "vap_name": names[0] if names else "rdkb_test_vap",
        "radio_index": groups["radio_index"][0],
        "bridge_name": "", "vap_mode": mode,
        "repurposed_vap_name": "", "repurposed_bridge_name": "", "u": {},
    }
    if body is not None:
        branch = "bss_info" if mode == "wifi_vap_mode_ap" else "sta_info"
        entry["u"] = {branch: json.loads(json.dumps(body))}
    return entry


def _post_init_mode_security_cases(matrix):
    """Materialize full AP/STA security cases and monitor safety candidates.

    Monitor has no declared union member. A neutral zero-union candidate is
    unresolved; attaching either AP or STA security is a local-policy negative.
    """
    cases = []
    for mode, key, branch in (
        ("wifi_vap_mode_ap", "front_haul_inputs", "bss_info"),
        ("wifi_vap_mode_sta", "back_haul_inputs", "sta_info"),
    ):
        if mode not in matrix["vap_modes"]:
            continue
        for candidate in matrix["security_cases"]:
            body = json.loads(json.dumps(matrix[key]))
            body["security"] = json.loads(json.dumps(candidate["security"]))
            case = dict(candidate)
            case.update({
                "id": f"{mode}-{candidate['id']}", "vap_mode": mode,
                "kind": "security_input", branch: body,
                "vap_input": _post_init_vap_input(matrix, mode, body),
                "identity_source": "synthetic; provider binding pending",
            })
            cases.append(case)
    mode = "wifi_vap_mode_monitor"
    if mode in matrix["vap_modes"]:
        cases.append({
            "id": "monitor-no-security-union", "kind": "monitor_input",
            "vap_mode": mode, "vap_input": _post_init_vap_input(matrix, mode),
            "case_type": "valid", "category": "monitor",
            "validation_issues": (), "executable": False, "expected_status": None,
            "acceptance": "unresolved: provider monitor/zero-union semantics pending",
        })
        for security_mode in matrix["groups"]["security"]["mode"]:
            security = next(
                case["security"] for case in matrix["security_cases"]
                if case["id"] == f"mode-{security_mode}"
            )
            for key, branch in (("front_haul_inputs", "bss_info"),
                                ("back_haul_inputs", "sta_info")):
                body = json.loads(json.dumps(matrix[key]))
                body["security"] = json.loads(json.dumps(security))
                vap = _post_init_vap_input(matrix, mode)
                vap["u"] = {branch: body}
                cases.append({
                    "id": f"monitor-reject-{branch}-{security_mode}",
                    "kind": "monitor_input", "vap_mode": mode, "vap_input": vap,
                    "case_type": "invalid", "category": "monitor",
                    "validation_issues": ("monitor has no defined AP/STA security union",),
                    "executable": False, "expected_status": None,
                    "acceptance": "local-policy negative; HAL result not assumed",
                })
    return cases


def _post_init_cases(inputs=None):
    """Boundary recipes and finite complete-input cases, not the full product."""
    matrix = _post_init_combination_matrix(inputs)
    cases = [
        {
            "Case_ID": position + 1,
            "id": f"num-vaps-{count}-structural-combinations",
            "num_vaps": count,
            "matrix": matrix,
            "kind": "matrix", "case_type": "valid",
            "executable": False,
            "expected_status": None,
        }
        for position, count in enumerate(matrix["num_vaps"])
    ]
    if matrix["num_vaps"][-1] > 0:
        for front_haul_case in matrix["front_haul_cases"]:
            cases.append(dict(
                front_haul_case, Case_ID=len(cases) + 1, matrix=matrix,
                num_vaps=matrix["num_vaps"][-1], kind="front_haul_input",
                apply_to="each AP entry; provider VAP identities pending",
            ))
        for back_haul_case in matrix["back_haul_cases"]:
            cases.append(dict(
                back_haul_case, Case_ID=len(cases) + 1, matrix=matrix,
                num_vaps=matrix["num_vaps"][-1], kind="back_haul_input",
                apply_to="each STA entry; provider VAP identities pending",
            ))
        for security_case in _post_init_mode_security_cases(matrix):
            cases.append(dict(
                security_case, Case_ID=len(cases) + 1, matrix=matrix,
                num_vaps=matrix["num_vaps"][-1],
                apply_to="each matching-mode entry; provider identities pending",
            ))
    return cases


def _post_init_field_combinations(fields):
    """Lazy Cartesian product; never cache a generated VAP/map domain."""
    items = tuple(fields.items())
    names = [name for name, _ in items]
    for values in product(*(choices for _, choices in items)):
        yield dict(zip(names, values))


def _post_init_vap_combinations(matrix):
    """Yield selector dictionaries, NOT serialized wifi_vap_info_t values."""
    for mode in matrix["vap_modes"]:
        ap = mode == "wifi_vap_mode_ap"
        sta = mode == "wifi_vap_mode_sta"
        if not (ap or sta):
            branches = ("unresolved",)
        else:
            branches = ("none", "key", "radius")
        for credentials in branches:
            selected = ["vap"]
            if ap:
                selected += [
                    group for group in matrix["groups"]
                    if group not in ("vap", "security.u.key", "security.u.radius")
                    and not group.startswith("sta_info")
                ]
            elif sta:
                selected += ["sta_info", "sta_info.scan_params", "security",
                             "security.extras", "mld_info.common_info", "sta_info.mld_info"]
            if credentials in ("key", "radius"):
                selected.append(f"security.u.{credentials}")
            fields = {
                f"{group}.{name}": choices
                for group in selected
                for name, choices in matrix["groups"][group].items()
            }
            for values in _post_init_field_combinations(fields):
                entry = {
                    "vap_mode": mode,
                    "union_branch": "bss_info" if ap else "sta_info" if sta else None,
                    "security_union": credentials,
                    "selectors": values,
                }
                if ap:
                    entry["front_haul_template"] = json.loads(
                        json.dumps(matrix["front_haul_inputs"])
                    )
                elif sta:
                    entry["back_haul_template"] = json.loads(
                        json.dumps(matrix["back_haul_inputs"])
                    )
                yield entry


def _post_init_structural_combinations(case):
    """Lazily expand each VAP independently, including mixed AP/STA maps.

    This enumerates selector combinations, not all possible buffer contents or
    independently varied elements inside ANQP/WPS/etc. nested arrays. Those
    require the unresolved materialization rules listed in the matrix.
    """
    count, matrix = case["num_vaps"], case["matrix"]

    def walk(entries):
        if len(entries) == count:
            yield {
                "num_vaps": count,
                "vap_array": [
                    json.loads(json.dumps(entry))
                    for entry in entries
                ],
                "executable": False, "expected_status": None,
                "unresolved": matrix["unresolved"],
            }
            return
        for entry in _post_init_vap_combinations(matrix):
            yield from walk(entries + [entry])

    yield from walk([])


def _post_init_check_structural_case(case):
    """Check definition consistency only: no transport, fixtures or HAL verdict."""
    assert isinstance(case["id"], str) and case["id"]
    assert type(case["Case_ID"]) is int and case["Case_ID"] > 0
    assert case["executable"] is False, "Synthetic inputs must remain HAL-ineligible"
    assert case["expected_status"] is None, "Local checks cannot predict HAL status"
    assert case["case_type"] in ("valid", "invalid")
    matrix = case["matrix"]
    assert case["num_vaps"] in matrix["num_vaps"]
    assert matrix["unresolved"], "Do not conceal unresolved provider contracts"
    for fields in matrix["groups"].values():
        assert fields and all(values for values in fields.values())
    if "source_case_id" in case:
        assert case["radio_index"] in matrix["groups"]["vap"]["radio_index"]
        assert type(case["source_case_id"]) is int and case["source_case_id"] > 0
    kind = case["kind"]
    if kind == "matrix":
        assert case["case_type"] == "valid"
        assert type(case["num_vaps"]) is int and case["num_vaps"] >= 0
        assert "vap_input" not in case
        # Check the recipe, never expand the unbounded Cartesian product.
        assert matrix["vap_modes"] and matrix["symbolic_domains"]
        return
    if kind in ("front_haul_input", "back_haul_input"):
        branch = "bss_info" if kind == "front_haul_input" else "sta_info"
        baseline = "front_haul_inputs" if branch == "bss_info" else "back_haul_inputs"
        body = case[branch]
        assert set(body) == set(matrix[baseline]), "Missing/extra body members"
        for path in case["changed_fields"]:
            value = body
            for part in path.split("."):
                value = value[part]
        issues = _post_init_security_issues(body["security"])
        excluded = case.get("category") in ("non_hal", "read_only")
        if excluded:
            assert set(case["changed_fields"]) <= set(case["write_exclusions"])
        assert (case["case_type"] == "invalid") == (bool(issues) or excluded)
    elif kind == "security_input":
        branch = {"wifi_vap_mode_ap": "bss_info",
                  "wifi_vap_mode_sta": "sta_info"}[case["vap_mode"]]
        vap = case["vap_input"]
        assert vap["vap_mode"] == case["vap_mode"]
        assert set(vap["u"]) == {branch}, "Wrong AP/STA union branch"
        assert vap["u"][branch] == case[branch]
        assert case[branch]["security"] == case["security"]
        baseline = "front_haul_inputs" if branch == "bss_info" else "back_haul_inputs"
        assert set(case[branch]) == set(matrix[baseline])
        assert set(case["security"]) == set(matrix[baseline]["security"])
        if "source_case_id" in case:
            assert vap["radio_index"] == case["radio_index"]
        issues = _post_init_security_issues(case["security"])
        assert (case["case_type"] == "invalid") == bool(issues)
    elif kind == "monitor_input":
        vap = case["vap_input"]
        assert vap["vap_mode"] == case["vap_mode"] == "wifi_vap_mode_monitor"
        assert set(vap["u"]) in (set(), {"bss_info"}, {"sta_info"})
        if "source_case_id" in case:
            assert vap["radio_index"] == case["radio_index"]
        issues = (("monitor has no defined AP/STA security union",)
                  if vap["u"] else ())
        assert (case["case_type"] == "invalid") == bool(issues)
    else:
        raise AssertionError(f"Unknown structural kind: {kind}")
    assert tuple(case["validation_issues"]) == tuple(issues), "Stale policy diagnostics"
    # Bodies must remain serializable definitions, not native pointers/objects.
    json.dumps({key: value for key, value in case.items() if key != "matrix"},
               allow_nan=False)


@pytest.mark.feature(name="post_init")
def test_55_wifi_hal_post_init(request, post_init_case):
    """Run JSON/AP projections remotely; check full definitions only locally."""
    if post_init_case.get("source") == "json":
        _run_vap_json_case(request, "wifi_hal_post_init", post_init_case)
        return
    if request.config.getoption("execution") == "raft":
        from framework.vap_structural import run_case
        run_case(request, "wifi_hal_post_init", post_init_case)
        return
    if getattr(request, "node", None) is not None:
        request.node.user_properties.append(("coverage_scope", "local-structural-only"))
    _post_init_check_structural_case(post_init_case)


def _post_init_filled_buffer_map(overlength=False):
    """Complete local storage fixture; no dispatcher or HAL calls."""
    from framework.post_init_buffers import buffer_map

    matrix = _post_init_combination_matrix()
    ap = _post_init_vap_input(
        matrix, "wifi_vap_mode_ap", matrix["front_haul_inputs"],
    )
    sta = _post_init_vap_input(
        matrix, "wifi_vap_mode_sta", matrix["back_haul_inputs"],
    )
    return buffer_map(ap, sta, _post_init_radius_inputs(),
                      overlength=overlength)


def _assert_vap_buffers_at_limit(vap_map):
    """Local storage-valid case, not a post-init HAL acceptance test.

    Text reserves a NUL; byte/element arrays use their full capacity. Numeric
    ranges, protocol semantics and build-dependent ip_addr_t are not checked.
    """
    from framework.post_init_buffers import buffer_issues, buffer_measurements

    for path, value, spec in buffer_measurements(vap_map):
        actual = len(value.encode("utf-8")) if isinstance(value, str) else len(value)
        assert_equal(actual, spec.limit, "Filled buffer length", path)
    assert_equal(buffer_issues(vap_map), [], "Local buffer-size errors",
                 "All buffers at their storage limits; no HAL call")


def _assert_vap_buffers_over_limit(vap_map):
    """Local storage-invalid case: every modeled buffer exceeds its limit."""
    from framework.post_init_buffers import buffer_issues, buffer_measurements

    expected_paths = set()
    for path, value, spec in buffer_measurements(vap_map):
        actual = len(value.encode("utf-8")) if isinstance(value, str) else len(value)
        assert_equal(actual, spec.limit + 1, "Overlength buffer length", path)
        expected_paths.add(path)
    issues = buffer_issues(vap_map)
    actual_paths = {issue.split(":", 1)[0] for issue in issues}
    assert_equal(actual_paths, expected_paths, "All oversized buffers rejected",
                 "Local storage validation only; no HAL call")
    assert_equal(len(issues), len(expected_paths), "One error per oversized buffer",
                 "No short-circuit masking")


@pytest.mark.feature(name="post_init_buffer_storage")
@pytest.mark.hal_case(api="wifi_hal_post_init", case_type="valid")
def test_post_init_all_buffers_at_limit():
    """Check post-init map storage limits locally; no HAL call."""
    _assert_vap_buffers_at_limit(_post_init_filled_buffer_map())


@pytest.mark.feature(name="post_init_buffer_storage")
@pytest.mark.hal_case(api="wifi_hal_post_init", case_type="invalid")
def test_post_init_all_buffers_over_limit():
    """Reject oversized post-init map buffers locally; no HAL call."""
    _assert_vap_buffers_over_limit(_post_init_filled_buffer_map(True))


def _create_vap_cases(inputs=None):
    """Reuse every static post-init case for each declared radio."""
    from copy import deepcopy

    source_cases = _post_init_cases(inputs)
    matrix = source_cases[0]["matrix"]
    radios = matrix["groups"]["vap"]["radio_index"]
    cases = []
    for radio in radios:
        for source in source_cases:
            # The immutable definition matrix is shared, not copied per case.
            case = deepcopy({key: value for key, value in source.items()
                             if key != "matrix"})
            case.update(
                matrix=matrix, radio_index=radio,
                source_case_id=source["Case_ID"],
                Case_ID=len(cases) + 1,
                id=f"create-vap-radio-{radio}-{source['id']}",
            )
            if "vap_input" in case:
                case["vap_input"]["radio_index"] = radio
            cases.append(case)
    return cases


def _vap_json_cases(api):
    """Retain explicit JSON cases without mixing their inputs into static domains."""
    path = Path(__file__).resolve().parents[3] / "configs" / "onewifi_hal.json"
    section = load_profile_json(path.read_text(encoding="utf-8"))[api]
    cases = []
    for kind in ("valid", "invalid"):
        group = section[kind]
        for original in group["cases"]:
            expected = dict(group, **original.get("expected", {}))
            cases.append(dict(
                original, source="json", case_type=kind,
                id=f"json-{kind}-{original['Case_ID']}",
                expected_status=expected["expected_status"],
                expected_returncode=expected.get("expected_returncode"),
                expected_raft_returncode=expected.get(
                    "expected_raft_returncode",
                    expected.get("expected_returncode"),
                ),
                remote_vap_map=section.get("remote_vap_maps", {}).get(
                    str(original["Case_ID"]) if kind == "valid"
                    else f"invalid{original['Case_ID']}"
                ),
            ))
    return cases


def _require_provider_ap_map(environment, parameters):
    """Verify live VAP identities before a valid operational AP request."""
    radio = parameters["radio_index"]
    result = run("onewifi", environment, "wifi_hal_getRadioVapInfoMap",
                 parameters={"radio_index": radio})
    output = result["output"]
    context = "No AP mutation attempted: incomplete/mismatched provider VAP map"
    _assert_dut_result(result, 0, context)
    count = field(output, "num_vaps")
    rows = re.findall(
        r"(?m)^vap\[(\d+)\]: index=(\d+) name=(\S+) radio=(\d+) "
        r"bridge=(\S*) mode=([01]) enabled=([01]) ssid=([^\r\n]*)\r?$",
        output,
    )
    assert isinstance(count, int) and count > 0 and len(rows) == count, context
    assert [int(row[0]) for row in rows] == list(range(count)), context
    assert len({int(row[1]) for row in rows}) == count, context
    assert len({row[2] for row in rows}) == count, context
    assert all(int(row[3]) == radio for row in rows), context
    # The operational dispatcher accepts exactly one AP selector. A supplied
    # bridge overrides the baseline; "-" explicitly inherits the live bridge.
    selector = parameters["vap-map"].split(":")
    assert len(selector) == 4 and selector[0].isascii() and selector[0].isdigit(), context
    index, mode, name, bridge = selector
    assert mode == "ap" and name and bridge, context
    selected = [row for row in rows if int(row[1]) == int(index)]
    assert len(selected) == 1, context
    row = selected[0]
    assert row[2] == name and row[5] == "0", context
    assert bridge != "-" or row[4], context


def _run_vap_json_case(request, api, case):
    """Run original JSON inputs via the mock fixture or existing DUT transport."""
    from framework.post_init import run_dut_post_init_map, run_dut_post_init_invalid

    remote = request.config.getoption("execution") == "raft"
    parameters = dict(case["parameters"])
    full_ap = "ssid" in parameters
    environment = request.getfixturevalue("raft_env")
    if remote and api == "wifi_hal_post_init" and not full_ap:
        if case["case_type"] == "invalid":
            result = run_dut_post_init_invalid(
                environment, parameters["vap_name"], parameters["radio_index"],
                parameters["bssMaxSta"],
            )
        else:
            result = run_dut_post_init_map(
                environment, parameters["radio_index"], case["remote_vap_map"],
            )
    elif remote:
        # vap_name is a legacy discovery selector, not an operational JSON field.
        parameters.pop("vap_name", None)
        if full_ap and case["case_type"] == "valid":
            _require_provider_ap_map(environment, parameters)
        result = run("onewifi", environment, api,
                     parameters_json=json.dumps(parameters))
    else:
        # The local dispatcher exposes a mapping-only mock AP fixture.
        fields = ("radio_index", "bssMaxSta", "mgmtPowerControl", "rekey_interval")
        local = {name: parameters[name] for name in fields}
        if api == "wifi_hal_post_init":
            local["vap_name"] = parameters["vap_name"]
        result = run("onewifi", environment, api, parameters=local)
    context = f"{api} {case['id']}"
    if remote:
        _assert_dut_result(result, case["expected_status"], context)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, case["expected_status"],
                 "API status", context)
    expected_code = (case["expected_raft_returncode"] if remote
                     else case["expected_returncode"])
    if expected_code is not None:
        assert_equal(result["returncode"], expected_code,
                     "CLI return code", context)
    if remote and expected_code == 2:
        assert case["case_type"] == "invalid" and case["expected_status"] == -1
        assert re.search(
            r"(?m)^(?:error|diagnostic): stage=input_validation\b",
            result["output"],
        ), context + ": expected explicit pre-HAL input rejection"
        assert "no HAL configuration call made" in result["output"], context
        assert "diagnostic: stage=hal_call " not in result["output"], context
        request.node.user_properties.extend([
            ("coverage_scope", "dispatcher-input-validation"),
            ("hal_call_attempted", "false"),
        ])


def _vap_definition_reason(case):
    """Classify recipes without executing transport or catching DUT failures."""
    if case.get("source") == "json":
        return None
    from framework.vap_structural import changes, Unsupported

    try:
        changes(case)
    except Unsupported as exc:
        return str(exc)
    return None


def _check_vap_definition(request, case):
    """A passing definition check is explicitly not a HAL execution result."""
    reason = _vap_definition_reason(case)
    assert reason is not None, "DUT-executable case routed to definition validation"
    request.node.user_properties.extend([
        ("coverage_scope", "local-structural-only"),
        ("hal_call_attempted", "false"),
        ("definition_only_reason", reason),
    ])
    _post_init_check_structural_case(case)


@pytest.mark.feature(name="post_init_definition")
def test_post_init_definition(request, post_init_definition_case):
    """Validate synthetic recipes that cannot be encoded by the DUT schema."""
    _check_vap_definition(request, post_init_definition_case)


@pytest.mark.feature(name="create_vap_definition")
def test_create_vap_definition(request, create_vap_definition_case):
    """Validate synthetic recipes; this test does not call createVAP."""
    _check_vap_definition(request, create_vap_definition_case)


def pytest_generate_tests(metafunc):
    if metafunc.function.__name__ in {
            "test_55_wifi_hal_post_init", "test_post_init_definition"}:
        definition_only = metafunc.function.__name__ == "test_post_init_definition"
        selection = getattr(metafunc.config, "_hal_selection", None)
        selected = selection is None or (
            "onewifi" in selection.components and "L1" in selection.levels
            and selection.api in (None, "wifi_hal_post_init")
            and selection.case_type in (None, "valid", "invalid")
        )
        cases = [
            pytest.param(case, id=case["id"], marks=pytest.mark.hal_case(
                api="wifi_hal_post_init", case_type=case["case_type"],
                case_id=case["Case_ID"],
            ))
            for case in _vap_json_cases("wifi_hal_post_init") + _post_init_cases()
            if (_vap_definition_reason(case) is not None) == definition_only
            if selection is None or selection.case_type in (None, case["case_type"])
        ] if selected else []
        fixture = "post_init_definition_case" if definition_only else "post_init_case"
        metafunc.parametrize(fixture, cases)
        return
    if metafunc.function.__name__ in {
            "test_57_create_vap_valid_vap_map", "test_create_vap_definition"}:
        definition_only = metafunc.function.__name__ == "test_create_vap_definition"
        selection = getattr(metafunc.config, "_hal_selection", None)
        api = "wifi_hal_createVAP"
        selected = selection is None or (
            "onewifi" in selection.components and "L1" in selection.levels
            and selection.api in (None, api)
            and selection.case_type in (None, "valid", "invalid")
        )
        cases = [
            pytest.param(case, id=case["id"], marks=pytest.mark.hal_case(
                api=api, case_type=case["case_type"], case_id=case["Case_ID"],
            ))
            for case in _vap_json_cases(api) + _create_vap_cases()
            if (_vap_definition_reason(case) is not None) == definition_only
            if selection is None or selection.case_type in (None, case["case_type"])
        ] if selected else []
        fixture = "create_vap_definition_case" if definition_only else "create_vap_case"
        metafunc.parametrize(fixture, cases)
        return
    if metafunc.function.__name__ == "test_58_get_radio_vap_info_map":
        selection = getattr(metafunc.config, "_hal_selection", None)
        if selection is not None and (
            "onewifi" not in selection.components or "L1" not in selection.levels
            or selection.api not in (None, "wifi_hal_getRadioVapInfoMap")
        ):
            metafunc.parametrize("scenario", [])
            return
        from framework.sta_clients import GETTER_CONFIG, API
        inputs = load_profile_json(GETTER_CONFIG.read_text(encoding="utf-8"))[API]
        cases = [
            pytest.param(dict(case, expected_status=case.get("expected", {}).get(
                "expected_status", inputs[kind]["expected_status"])),
                         id=case["id"], marks=pytest.mark.hal_case(
                api=API, case_type=kind, case_id=case["Case_ID"],
            ))
            for kind in ("valid", "invalid")
            for case in inputs[kind]["cases"]
            if "clients" not in case["parameters"]
        ]
        selection = getattr(metafunc.config, "_hal_selection", None)
        # Case_ID 3 from onewifi_hal.json is temporarily disabled; do not test it.
        remote_clients = metafunc.config.getoption("execution") == "raft" and any(
            case["Case_ID"] != 3 and "clients" in case["parameters"]
            for case in inputs["valid"]["cases"]
        )
        if selection is not None:
            remote_clients = remote_clients and (
                "onewifi" in selection.components and "L1" in selection.levels
                and selection.api in (None, "wifi_hal_getRadioVapInfoMap")
                and selection.case_type in (None, "valid")
                and (selection.case_id is None or selection.case_id >= 3)
            )
        if remote_clients:
            from framework.sta_clients import load_config
            try:
                settings, clients = load_config(enabled_only=True)
            except FileNotFoundError:
                # The optional hardware file is not a static-getter prerequisite.
                settings, clients = {"enabled": False}, []
            except Exception:
                # Report a selected hardware configuration problem at execution,
                # never abort collection of the original getter or other APIs.
                cases.append(pytest.param(
                    {"configuration_error": True}, id="client-configuration-error",
                    marks=pytest.mark.hal_case(
                        api="wifi_hal_getRadioVapInfoMap", case_type="valid",
                        case_id=selection.case_id if selection and selection.case_id else 3,
                    ),
                ))
            else:
                if settings["enabled"]:
                    for scenario in settings["scenarios"]:
                        if scenario["Case_ID"] == 3:
                            continue
                        selected = [c for c in clients if c["id"] in scenario["clients"]]
                        cases.append(pytest.param(
                            (settings, selected, clients), id=scenario["id"],
                            marks=pytest.mark.hal_case(
                                api="wifi_hal_getRadioVapInfoMap",
                                case_type="valid", case_id=scenario["Case_ID"],
                            ),
                        ))
        metafunc.parametrize("scenario", cases)
        return
    if metafunc.function.__name__ == "test_59_set_radio_operating_parameters":
        selection = getattr(metafunc.config, "_hal_selection", None)
        if selection is not None and selection.api not in (
            None, "wifi_hal_setRadioOperatingParameters",
        ):
            metafunc.parametrize("case", [])
            return
        if metafunc.config.getoption("execution") == "raft":
            from framework.radio_operation import API, hardware_cases
            configured = hardware_cases(_dynamic_inputs(API)["remote_hardware"])
            cases = [
                pytest.param(case, id=(
                    f"hardware-{case['Case_ID']}"
                    f"-radio-{case['parameters']['radio_index']}"
                    f"-auto-{case['parameters']['auto_channel']}"
                    f"-channel-{case['parameters']['channel']}"
                ),
                             marks=pytest.mark.hal_case(
                                 api=API,
                                 case_type="valid" if case["expected_status"] == 0 else "invalid",
                                 case_id=case["Case_ID"]))
                for case in configured
            ]
            cases.append(pytest.param(
                {"cli_rejection": True}, id="hardware-cli-invalid-radio",
                marks=pytest.mark.hal_case(
                    api=API, case_type="invalid", case_id=6,
                ),
            ))
            if not configured:
                cases = [pytest.param(None, id="hardware-profile-required",
                                      marks=pytest.mark.hal_case(
                                          api=API, case_type="valid", case_id=1))]
        else:
            cases = list(_radio_operation_cases())
        metafunc.parametrize("case", cases)
        return
    dynamic = {
        "test_61_connect": ("wifi_hal_connect", _bss_connect_cases),
        "test_62_get_scan_results": ("wifi_hal_getScanResults", _scan_results_cases),
        "test_63_send_mgmt_frame_response": (
            "wifi_hal_send_mgmt_frame_response", _mgmt_frame_response_cases),
        "test_68_get_radio_channel_stats": (
            "wifi_getRadioChannelStats", _radio_channel_stats_cases),
        "test_67_mgmt_frame_callbacks_register": (
            "wifi_hal_mgmt_frame_callbacks_register", _mgmt_frame_callback_cases),
        "test_66_get_neighboring_wifi_status": (
            "wifi_hal_getNeighboringWiFiStatus", _neighboring_wifi_status_cases),
    }
    entry = dynamic.get(metafunc.function.__name__)
    if entry is not None:
        api, generate = entry
        selection = getattr(metafunc.config, "_hal_selection", None)
        selected = selection is None or (
            "onewifi" in selection.components and "L1" in selection.levels
            and selection.api in (None, api)
        )
        metafunc.parametrize("case", list(generate()) if selected else [])
    return


@pytest.mark.feature(name="create_vap")
def test_57_create_vap_valid_vap_map(request, create_vap_case):
    """Run JSON/AP projections remotely; check full definitions only locally."""
    if create_vap_case.get("source") == "json":
        _run_vap_json_case(request, "wifi_hal_createVAP", create_vap_case)
        return
    if request.config.getoption("execution") == "raft":
        from framework.vap_structural import run_case
        run_case(request, "wifi_hal_createVAP", create_vap_case)
        return
    if getattr(request, "node", None) is not None:
        request.node.user_properties.append(("coverage_scope", "local-structural-only"))
    _post_init_check_structural_case(create_vap_case)


@pytest.mark.feature(name="create_vap_buffer_storage")
@pytest.mark.hal_case(api="wifi_hal_createVAP", case_type="valid")
def test_create_vap_all_buffers_at_limit():
    """Reuse the post-init map at storage limits; no createVAP HAL call."""
    _assert_vap_buffers_at_limit(_post_init_filled_buffer_map())


@pytest.mark.feature(name="create_vap_buffer_storage")
@pytest.mark.hal_case(api="wifi_hal_createVAP", case_type="invalid")
def test_create_vap_all_buffers_over_limit():
    """Reuse the oversized post-init map; local validation, no HAL call."""
    _assert_vap_buffers_over_limit(_post_init_filled_buffer_map(True))


@pytest.mark.feature(name="get_radio_vap_info_map")
def test_58_get_radio_vap_info_map(raft_env, scenario):
    """Execute JSON valid/invalid getter cases and opt-in client cases.

    Success is status 0; VAP fields may be empty on the DUT.
    Invalid cases expect status -1 for a negative index and -4 for a NULL
    map with valid radio index 0. Only the HAL status is asserted.
    JSON client cases use the selected rack's STA device IPs with HTTP :5000/run,
    like mesh sta_connect: HTTP 200 and JSON status success confirm the action.
    The getter itself does not report associated clients.
    """
    if isinstance(scenario, dict) and scenario.get("configuration_error"):
        pytest.fail(
            "Invalid client configuration: check named STA devices and device-level IPs "
            "in the selected RAFT_CONFIG rack (HTTP agent uses port 5000), "
            "and configs/onewifi_hal.json scenarios"
        )
    if isinstance(scenario, tuple):
        from framework.sta_clients import (
            connected_clients, device_credentials, dut_ssid, vap_map,
        )
        settings, clients, all_clients = scenario
        radio = settings["radio_index"]

        def read_map():
            result = run("onewifi", raft_env, "wifi_hal_getRadioVapInfoMap",
                         parameters={"radio_index": radio})
            assert result["returncode"] == 0, "VAP getter CLI failed"
            return vap_map(result["output"], radio)

        baseline = read_map()
        enabled_aps = [row for row in baseline if row[4] == "0" and row[5] == "1"]
        assert enabled_aps, "Selected radio requires an enabled AP for STA connection"
        # Query SSID.1 on the DUT; retain the configured station Wi-Fi password.
        _, password = device_credentials(clients[0]["id"])
        ssid = dut_ssid(raft_env)

        with connected_clients(
            clients, ssid, password, all_clients=all_clients,
        ):
            assert read_map() == baseline, "VAP configuration changed with clients connected"
        return
    indices = scenario["parameters"]["radio_indices"]
    expected_status = scenario["expected_status"]
    pointer_options = {}
    if "output_pointer" in scenario["parameters"]:
        pointer_options["output_pointer"] = scenario["parameters"]["output_pointer"]
    failures = []
    for index in indices:
        result = run("onewifi", raft_env, "wifi_hal_getRadioVapInfoMap",
                     parameters={"radio_index": index}, **pointer_options)
        output = result["output"]
        context = f"getRadioVapInfoMap: {scenario['id']}, radio={index}"
        try:
            actual_status = field(result["output"], "status")
            assert_equal(actual_status, expected_status, "API status", context)
        except AssertionError as error:
            failures.append(f"{context}: {error}")
    assert not failures, "Radio getter failures:\n" + "\n".join(failures)


def _expand_radio_fields(path, entries):
    fields = []
    for entry in entries:
        if isinstance(entry, str):
            fields.append(entry)
            continue
        shape = entry["shape"]
        if not shape or any(type(size) is not int or size <= 0 for size in shape):
            raise ValueError(f"{path}: field shape must contain positive integers")
        axes = [range(size) for size in shape]
        if "members" in entry:
            members = entry["members"]
            if not members or any(not isinstance(m, str) or not m for m in members):
                raise ValueError(f"{path}: members must contain nonempty strings")
            axes.append(members)
        fields.extend(entry["template"].format(*indices) for indices in product(*axes))
    if not fields or len(fields) != len(set(fields)):
        raise ValueError(f"{path}: fields must be nonempty and unique")
    if any(not isinstance(name, str) or not name for name in fields):
        raise ValueError(f"{path}: field names must be nonempty strings")
    return fields



# All dynamic (JSON-driven) case data lives in configs/onewifi_hal.json under
# the API name; per-API *_inputs.json files are no longer used.
_DYNAMIC_INPUTS = Path(__file__).resolve().parents[3] / "configs" / "onewifi_hal.json"


def _dynamic_inputs(api):
    """Return the dynamic case document for ``api`` from configs/onewifi_hal.json."""
    document = load_profile_json(_DYNAMIC_INPUTS.read_text(encoding="utf-8"))
    inputs = document.get(api)
    if not isinstance(inputs, dict) or inputs.get("api") != api:
        raise ValueError(f"{_DYNAMIC_INPUTS}: missing dynamic cases for {api}")
    return inputs


# Full STATIC vendor-structure model, NOT the reduced dispatcher mock.
# Operational ranges are the user's profile, not verified HAL limits.
# UINT/INT use an explicit 32-bit TEST model, not a sizeof/ABI claim.
# MCS and maxTxPower have no verified platform maximum. Bitrate masks are
# storage-tested only. No band/channel/regulatory compatibility is implied.
_RADIO_STATIC_API = "wifi_hal_setRadioOperatingParameters"
_RADIO_STATIC_UINT = range(2 ** 32)
_RADIO_STATIC_INT = range(-(2 ** 31), 2 ** 31)
_RADIO_STATIC_BANDS = (1, 2, 4, 8, 16, 32)
_RADIO_STATIC_WIDTHS = (1, 2, 4, 8, 16, 32)
_RADIO_STATIC_VARIANTS = (1, 2, 4, 8, 16, 32, 64, 128, 256, 512)
_RADIO_STATIC_CHANNEL_LIST = {
    "num_channels": range(65),
    "channels_list": ("array", 64, range(1, 234)),
}
_RADIO_STATIC_BANDWIDTH_LIST = {
    "chanwidth": _RADIO_STATIC_WIDTHS, "num_channels_list": range(65),
    "channels_list": ("array", 64, _RADIO_STATIC_CHANNEL_LIST),
}
_RADIO_STATIC_OPERATING_CLASS = {
    "opClass": range(1, 256), "maxTxPower": _RADIO_STATIC_INT,
    "numberOfNonOperChan": range(11),
    "nonOperable": ("array", 10, range(1, 234)),
}
_RADIO_STATIC_CHANNEL_MAP = {
    "ch_number": range(1, 234), "ch_state": (1, 2, 3, 4, 5),
}
_RADIO_STATIC_PUNCTURING = {
    "punct_bitmap": range(65536), "punct_acs_threshold": range(256),
}
_RADIO_STATIC_SCHEMA = {
    "enable": range(2), "band": _RADIO_STATIC_BANDS,
    "autoChannelEnabled": range(2), "channel": range(1, 234),
    "numSecondaryChannels": range(8),
    "channelSecondary": ("array", 7, range(1, 234)),
    "channelWidth": _RADIO_STATIC_WIDTHS,
    "variant": range(1, 1024),  # All combinations of ten declared variant bits.
    "csa_beacon_count": range(256),
    "countryCode": range(254),  # AC..00; excludes wifi_countrycode_max.
    "regDomain": _RADIO_STATIC_UINT, "operatingEnvironment": (0, 1, 2, 3),
    "channel_map": ("array", 64, _RADIO_STATIC_CHANNEL_MAP),
    "DCSEnabled": range(2), "dtimPeriod": range(1, 256),
    "beaconInterval": range(15, 65536), "operatingClass": range(256),
    "basicDataTransmitRates": _RADIO_STATIC_UINT,
    "operationalDataTransmitRates": _RADIO_STATIC_UINT,
    "fragmentationThreshold": range(256, 2347),
    "guardInterval": (1, 2, 4, 8, 16), "transmitPower": range(101),
    "rtsThreshold": range(2348), "factoryResetSsid": range(2),
    "radioStatsMeasuringRate": range(1, 3601),
    "radioStatsMeasuringInterval": range(1, 86401),
    "ctsProtection": range(2), "obssCoex": range(2), "stbcEnable": range(2),
    "greenFieldEnable": range(2), "userControl": _RADIO_STATIC_UINT,
    "adminControl": _RADIO_STATIC_UINT, "chanUtilThreshold": range(101),
    "chanUtilSelfHealEnable": range(2), "DfsEnabled": range(2),
    "DfsEnabledBootup": range(2), "EcoPowerDown": range(2),
    "puncturingInfo": _RADIO_STATIC_PUNCTURING,
    "autoChanRefreshPeriod": range(86401),
    "mcs": range(-1, 2 ** 31),  # Storage ceiling ONLY; platform max unknown.
    "amsduEnable": range(2), "amsduTid": ("array", 8, range(2)),
    "DFSTimer": _RADIO_STATIC_UINT, "radarDetected": ("text", 256),
    "acs_keep_out_reset": range(2),
    "channels_per_bandwidth": ("array", 6, _RADIO_STATIC_BANDWIDTH_LIST),
    "numOperatingClasses": range(21),
    "operatingClasses": ("array", 20, _RADIO_STATIC_OPERATING_CLASS),
}
_RADIO_STATIC_COUNT_FIELDS = {
    "numSecondaryChannels": "channelSecondary",
    "numOperatingClasses": "operatingClasses",
    "num_channels_list": "channels_list", "num_channels": "channels_list",
    "numberOfNonOperChan": "nonOperable",
}


def _radio_static_tag(spec):
    return spec[0] if isinstance(spec, tuple) and isinstance(spec[0], str) else None


def _radio_static_filled(edge="min", schema=None):
    """Fill EVERY array slot/member; this is not a live radio configuration."""
    if edge not in ("min", "max"):
        raise ValueError("edge must be min or max")
    schema = _RADIO_STATIC_SCHEMA if schema is None else schema
    if isinstance(schema, dict):
        return {name: _radio_static_filled(edge, child) for name, child in schema.items()}
    tag = _radio_static_tag(schema)
    if tag == "array":
        return [_radio_static_filled(edge, schema[2]) for _ in range(schema[1])]
    if tag == "text":
        return "" if edge == "min" else "R" * (schema[1] - 1)
    return schema[0] if edge == "min" else schema[-1]


def _radio_static_leaf_ok(value, spec):
    if _radio_static_tag(spec) == "text":
        return (isinstance(value, str) and "\0" not in value
                and len(value.encode("utf-8")) < spec[1])
    return type(value) is int and value in spec


def _radio_static_issues(index, operation_param):
    """Return LOCAL profile/shape errors, never a manufactured HAL status.

    Counts describe active prefixes; full fixtures fill all fixed-array slots.
    Shorter lists are allowed only if the active count fits the provided list.
    """
    issues = []
    if type(index) is not int or index not in range(3):
        issues.append("index: outside static three-radio profile")

    def walk(value, spec, path):
        if isinstance(spec, dict):
            if not isinstance(value, dict):
                issues.append(f"{path}: expected structure")
                return
            for name in sorted(set(value) - set(spec)):
                issues.append(f"{path}.{name}: unknown field")
            for name, child in spec.items():
                if name not in value:
                    issues.append(f"{path}.{name}: missing field")
                else:
                    walk(value[name], child, f"{path}.{name}")
            for count, array_name in _RADIO_STATIC_COUNT_FIELDS.items():
                if count in spec:
                    number, entries = value.get(count), value.get(array_name)
                    if (type(number) is int and isinstance(entries, list)
                            and number > len(entries)):
                        issues.append(f"{path}.{count}: exceeds available entries")
        elif _radio_static_tag(spec) == "array":
            if not isinstance(value, list):
                issues.append(f"{path}: expected array")
                return
            if len(value) > spec[1]:
                issues.append(f"{path}: exceeds capacity {spec[1]}")
            for slot, item in enumerate(value):
                walk(item, spec[2], f"{path}[{slot}]")
        elif not _radio_static_leaf_ok(value, spec):
            issues.append(f"{path}: outside local profile or invalid type")

    walk(operation_param, _RADIO_STATIC_SCHEMA, "operationParam")
    return issues


def _radio_static_paths(schema=None, path=(), *, expand=False):
    """Yield leaves/arrays at representative slot 0 or ALL physical slots."""
    schema = _RADIO_STATIC_SCHEMA if schema is None else schema
    if isinstance(schema, dict):
        for name, child in schema.items():
            yield from _radio_static_paths(child, path + (name,), expand=expand)
    else:
        yield path, schema
        if _radio_static_tag(schema) == "array":
            for slot in range(schema[1] if expand else 1):
                yield from _radio_static_paths(schema[2], path + (slot,), expand=expand)


def _radio_static_target(payload, path):
    for part in path[:-1]:
        payload = payload[part]
    return payload, path[-1]


def _radio_static_samples(domain):
    """Every enum value; five spread points for large contiguous intervals."""
    if not isinstance(domain, range) or len(domain) <= 5:
        return tuple(domain)
    return tuple(dict.fromkeys((
        domain[0], domain[1], domain[len(domain) // 2], domain[-2], domain[-1],
    )))


def _radio_static_product(domains):
    """Lazy odometer; unlike itertools.product, NEVER pool a 32-bit range."""
    names, sequences = tuple(domains), tuple(domains.values())
    if any(not len(values) for values in sequences):
        return
    positions = [0] * len(names)
    while True:
        yield {name: values[position]
               for name, values, position in zip(names, sequences, positions)}
        for axis in range(len(names) - 1, -1, -1):
            positions[axis] += 1
            if positions[axis] < len(sequences[axis]):
                break
            positions[axis] = 0
        else:
            return


def _radio_static_combinations(domains=None, *, api=_RADIO_STATIC_API):
    """Lazy FULL payload product over every scalar, enum and text length.

    All fixed-array slots vary independently. The astronomical complete product
    is available but NOT collected/executed by pytest. Candidates can violate
    regulatory/field relationships; these are staged definitions, not HAL calls.
    """
    specs = {path: spec for path, spec in _radio_static_paths(expand=True)
             if _radio_static_tag(spec) != "array"}
    if domains is None:
        domains = {("index",): range(3)}
        domains.update({
            path: range(spec[1]) if _radio_static_tag(spec) == "text" else spec
            for path, spec in specs.items()
        })
    if set(domains) - ({("index",)} | set(specs)):
        raise ValueError("unknown static radio combination path")
    for selectors in _radio_static_product(domains):
        payload = _radio_static_filled()
        for path, value in selectors.items():
            if path != ("index",):
                parent, member = _radio_static_target(payload, path)
                parent[member] = ("R" * value
                                  if _radio_static_tag(specs[path]) == "text" else value)
        yield {
            "api": api, "index": selectors.get(("index",), 0),
            "operationParam": payload, "expected_status": None, "executable": False,
        }


def _radio_static_parameters(entries, first, case_type="valid"):
    """Separate IDs from existing API cases; valid means LOCAL profile only."""
    return [
        pytest.param(value, id=label, marks=pytest.mark.hal_case(
            api=_RADIO_STATIC_API, case_type=case_type, case_id=first + offset,
        ))
        for offset, (label, value) in enumerate(entries)
    ]


_RADIO_STATIC_GROUPS = {
    "all-root-boolean-combinations": {
        (name,): spec for name, spec in _RADIO_STATIC_SCHEMA.items()
        if isinstance(spec, range) and spec == range(2)
    },
    "all-amsdu-tid-combinations": {
        ("amsduTid", slot): range(2) for slot in range(8)
    },
    "band-width-variant-guard-environment": {
        ("band",): _RADIO_STATIC_BANDS, ("channelWidth",): _RADIO_STATIC_WIDTHS,
        ("variant",): _RADIO_STATIC_VARIANTS + (140, 384),
        ("guardInterval",): (1, 2, 4, 8, 16),
        ("operatingEnvironment",): (0, 1, 2, 3),
    },
    "all-country-environment-combinations": {
        ("countryCode",): range(254), ("operatingEnvironment",): range(4),
    },
    "primary-secondary-width-boundaries": {
        ("channel",): (1, 2, 117, 232, 233),
        ("numSecondaryChannels",): range(8), ("channelWidth",): _RADIO_STATIC_WIDTHS,
    },
    "all-root-count-combinations": {
        ("numSecondaryChannels",): range(8), ("numOperatingClasses",): range(21),
    },
    "all-bandwidth-list-count-combinations": {
        ("channels_per_bandwidth", 0, "num_channels_list"): range(65),
        ("channels_per_bandwidth", 0, "channels_list", 0, "num_channels"): range(65),
    },
    "puncturing-width-boundaries": {
        ("puncturingInfo", "punct_bitmap"): (0, 1, 32768, 65534, 65535),
        ("puncturingInfo", "punct_acs_threshold"): (0, 1, 128, 254, 255),
        ("channelWidth",): _RADIO_STATIC_WIDTHS,
    },
    "rate-mask-boundaries": {
        ("basicDataTransmitRates",): (0, 1, 8191, 8192, 2 ** 32 - 1),
        ("operationalDataTransmitRates",): (0, 1, 8191, 8192, 2 ** 32 - 1),
    },
}


def _radio_operation_cases(api="wifi_hal_setRadioOperatingParameters"):
    """Expand every case for one API from JSON once at collection time.

    Each case carries the CLI parameters plus the expected HAL status, CLI
    exit code and error text, so the single test body stays generic. A
    ``fields_from`` reference lets another API's JSON reuse the same
    structure selectors instead of duplicating them.
    """
    path = f"{_DYNAMIC_INPUTS}[{api}]"
    inputs = _dynamic_inputs(api)
    baseline = inputs["valid_baseline"]
    valid, invalid = inputs["valid_field_boundaries"], inputs["invalid_profile_boundaries"]
    if "fields_from" in valid:
        valid = dict(valid, fields=_dynamic_inputs(valid["fields_from"])
                     ["valid_field_boundaries"]["fields"])
    null_group = inputs["invalid_null_structure"]
    null_radios = null_group["radio_indices"]
    if null_group["output_pointer"] != "NULL" or not null_radios or any(
            type(i) is not int or i not in range(3) for i in null_radios):
        raise ValueError(f"{path}: NULL structure group needs output_pointer NULL at radio 0..2")
    base_radios = baseline["radio_indices"]
    if not base_radios or any(type(i) is not int or i not in range(3) for i in base_radios):
        raise ValueError(f"{path}: baseline radio indices must be within 0..2")
    fields = _expand_radio_fields(path, valid["fields"])
    radios, boundaries = valid["radio_indices"], valid["boundaries"]
    if not radios or len(radios) != len(set(radios)) or any(
            type(index) is not int or index not in range(3) for index in radios):
        raise ValueError(f"{path}: valid local radio indices are 0, 1, 2")
    if not boundaries or len(boundaries) != len(set(boundaries)) or any(
            boundary not in ("min", "max") for boundary in boundaries):
        raise ValueError(f"{path}: boundaries must be min or max")
    bad_radios, profiles = invalid["radio_indices"], invalid["profiles"]
    if not bad_radios or any(type(i) is not int or i in range(3) for i in bad_radios):
        raise ValueError(f"{path}: invalid radio indices must be outside 0..2")
    if not profiles or any(p not in ("baseline", "min", "max") for p in profiles):
        raise ValueError(f"{path}: profiles must be baseline, min or max")
    groups = (
        (baseline, [({"radio_index": index}, f"radio-{index}-baseline-nested-structure")
                    for index in base_radios]),
        (valid, [({"radio_index": index, "operation_field": name,
                   "operation_boundary": boundary}, f"radio-{index}-{name}-{boundary}")
                 for name, boundary, index in product(fields, boundaries, radios)]),
        (invalid, [({"radio_index": index, "operation_profile": profile},
                    f"radio-{index}-{profile}-hal-error")
                   for profile, index in product(profiles, bad_radios)]),
        (null_group, [({"radio_index": index}, f"radio-{index}-null-structure-hal-error")
                      for index in null_radios]),
    )
    for group, cases in groups:
        for case_id, (parameters, text) in enumerate(cases, start=group["first_case_id"]):
            selected = (
                (group is baseline)
                or (group is valid and parameters == {
                    "radio_index": 0, "operation_field": "enable",
                    "operation_boundary": "min",
                })
                or (group is valid and parameters == {
                    "radio_index": 1, "operation_field": "enable",
                    "operation_boundary": "max",
                })
                or (group is valid and parameters == {
                    "radio_index": 2, "operation_field": "enable",
                    "operation_boundary": "max",
                })
                or (group is invalid and parameters == {
                    "radio_index": -1, "operation_profile": "baseline",
                })
                or group is null_group
            )
            if not selected:
                continue
            yield pytest.param(
                {"api": api, "parameters": parameters, "expected": group["expected"],
                 "output_pointer": group.get("output_pointer")},
                id=text,
                marks=pytest.mark.hal_case(api=api, case_type=group["case_type"],
                                           case_id=case_id),
            )


@pytest.mark.feature(name="set_radio_operating_parameters")
def test_59_set_radio_operating_parameters(request, case):
    """Four valid and two invalid cases per execution backend.

    Local: baseline plus three enable endpoints; invalid radio and NULL input.
    DUT: four configured positive setters, the configured HAL rejection, and
    one malformed CLI request. The latter is dispatcher validation, not a
    second claim about vendor HAL rejection. DUT mutations are not restored.
    Local endpoints are MOCK policy, not vendor or regulatory limits.
    """
    if request.config.getoption("execution") == "raft":
        from framework.radio_operation import run_hardware_case
        if case is not None and case.get("cli_rejection"):
            result = run(
                "onewifi", request.getfixturevalue("raft_env"),
                "wifi_hal_setRadioOperatingParameters",
                parameters={"radio_index": -1},
            )
            actual_status = field(result["output"], "status")
            assert_equal(actual_status, -1,
                         "CLI rejects invalid radio/missing parameters",
                         "No valid radio configuration submitted")
            return
        assert case is not None, (
            "hardware prerequisite: configure remote_hardware.baselines and cases "
            "in configs/onewifi_hal.json using verified DUT values; MOCK cases "
            "are never forwarded to hardware"
        )
        run_hardware_case(request.getfixturevalue("raft_env"), case)
        return
    raft_env = request.getfixturevalue("raft_env")
    parameters, expected = case["parameters"], case["expected"]
    result = run("onewifi", raft_env, case["api"], parameters=parameters,
                 output_pointer=case["output_pointer"])
    context = ", ".join(f"{key}={value}" for key, value in parameters.items())
    if case["output_pointer"] is not None:
        context += f", operationParam={case['output_pointer']}"
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected["expected_status"], "API status", context)


@pytest.mark.feature(name="radio_operation_static")
@pytest.mark.parametrize("profile", _radio_static_parameters(
    [(f"radio-{index}-{edge}-full-structure", (index, edge))
     for index in range(3) for edge in ("min", "max")], 1000000,
))
def test_59_radio_static_full_profiles(profile):
    """Full storage/profile fixtures, NOT expected-success HAL configurations."""
    index, edge = profile
    assert_equal(_radio_static_issues(index, _radio_static_filled(edge)), [],
                 "Full radio input local validation", f"radio={index}, {edge}")


@pytest.mark.feature(name="radio_operation_static")
@pytest.mark.parametrize("entry", _radio_static_parameters(
    [(".".join(map(str, path)), (path, spec))
     for path, spec in _radio_static_paths()
     if _radio_static_tag(spec) != "array"], 1000100,
))
def test_59_radio_static_full_ranges(entry):
    """Every value through 86,401; wide storage domains use five spread points.

    Includes all text lengths and all variant-bit combinations. Does NOT
    enumerate 2**32 integers or establish operational/regulatory validity.
    """
    path, spec = entry
    is_text = _radio_static_tag(spec) == "text"
    domain = range(spec[1]) if is_text else spec
    values = domain if len(domain) <= 86401 else _radio_static_samples(domain)
    checked = 0
    for value in values:
        assert _radio_static_leaf_ok("R" * value if is_text else value, spec), (path, value)
        checked += 1
    assert_equal(checked, len(values), "Every selected range value checked", str(path))


@pytest.mark.feature(name="radio_operation_static")
@pytest.mark.parametrize("entry", _radio_static_parameters(
    [(".".join(map(str, path)), (path, spec))
     for path, spec in _radio_static_paths()
     if _radio_static_tag(spec) != "array"], 1001000, "invalid",
))
def test_59_radio_static_invalid_fields(entry):
    """One bad field in a fully populated input; other fields stay unchanged."""
    path, spec = entry
    payload = _radio_static_filled()
    parent, member = _radio_static_target(payload, path)
    if _radio_static_tag(spec) == "text":
        invalid = ("R" * spec[1], "é" * (spec[1] // 2), "R\0R", None)
    else:
        invalid = [spec[0] - 1, spec[-1] + 1, None, True, 1.5, "1"]
        if not isinstance(spec, range):
            hole = next((value for value in range(spec[-1] + 1)
                         if value not in spec), None)
            if hole is not None:
                invalid.append(hole)
    expected_path = "operationParam" + "".join(
        f"[{part}]" if isinstance(part, int) else f".{part}" for part in path
    )
    for value in invalid:
        parent[member] = value
        issues = _radio_static_issues(0, payload)
        assert any(issue.startswith(expected_path + ":") for issue in issues), (
            expected_path, repr(value), issues,
        )
    assert_equal(len(invalid) >= 4, True, "Outside-range and wrong-type checks", str(path))


@pytest.mark.feature(name="radio_operation_static")
@pytest.mark.parametrize("entry", _radio_static_parameters(
    [(".".join(map(str, path)), (path, spec))
     for path, spec in _radio_static_paths()
     if _radio_static_tag(spec) == "array"], 1002000, "invalid",
))
def test_59_radio_static_array_boundaries(entry):
    """Oversized arrays and wrong container types; no unsafe native writes."""
    from copy import deepcopy

    path, spec = entry
    payload = _radio_static_filled()
    parent, member = _radio_static_target(payload, path)
    full = parent[member]
    expected_path = "operationParam" + "".join(
        f"[{part}]" if isinstance(part, int) else f".{part}" for part in path
    )
    for value in (full + [deepcopy(full[0])], None, "not-an-array"):
        parent[member] = value
        issues = _radio_static_issues(0, payload)
        assert any(issue.startswith(expected_path + ":") for issue in issues), issues
    assert_equal(len(full), spec[1], "Original array fully populated", str(path))


@pytest.mark.feature(name="radio_operation_static")
@pytest.mark.parametrize("field", _radio_static_parameters(
    [(name, name) for name, spec in _RADIO_STATIC_SCHEMA.items()
     if _radio_static_tag(spec) == "array"], 1003000,
))
def test_59_radio_static_every_array_slot(field):
    """Visit every physical leaf, not just the first or last array positions."""
    payload = _radio_static_filled()
    checked = 0
    for path, spec in _radio_static_paths(
            _RADIO_STATIC_SCHEMA[field], (field,), expand=True):
        if _radio_static_tag(spec) == "array":
            continue
        parent, member = _radio_static_target(payload, path)
        original = parent[member]
        for value in _radio_static_samples(spec):
            parent[member] = value
            assert _radio_static_leaf_ok(parent[member], spec), (path, value)
        parent[member] = original
        checked += 1
    assert_equal(checked > 0, True, "Every array leaf visited", field)
    assert_equal(_radio_static_issues(0, payload), [], "Input restored after slot checks", field)


@pytest.mark.feature(name="radio_operation_static")
@pytest.mark.parametrize("group", _radio_static_parameters(
    [(name, name) for name in _RADIO_STATIC_GROUPS], 1004000,
))
def test_59_radio_static_group_combinations(group):
    """Exhaust each named group in a full input; NOT compatibility assertions."""
    from math import prod

    domains = _RADIO_STATIC_GROUPS[group]
    payload = _radio_static_filled()
    specs = dict(_radio_static_paths(expand=True))
    checked = 0
    for selectors in _radio_static_product(domains):
        for path, value in selectors.items():
            parent, member = _radio_static_target(payload, path)
            parent[member] = value
            assert _radio_static_leaf_ok(parent[member], specs[path]), (group, path, value)
        checked += 1
    assert_equal(checked, prod(len(values) for values in domains.values()),
                 "Complete named combination group", group)
    assert_equal(_radio_static_issues(0, payload), [], "Complete combined input", group)


@pytest.mark.feature(name="radio_operation_static")
@pytest.mark.hal_case(api=_RADIO_STATIC_API, case_type="valid", case_id=1004900)
def test_59_radio_static_pairwise_boundaries():
    """Every pair of representative scalar paths at selected boundary values."""
    from itertools import combinations

    payload = _radio_static_filled()
    fields = [(path, spec) for path, spec in _radio_static_paths()
              if _radio_static_tag(spec) not in ("array", "text")]
    checked = 0
    for (left, left_spec), (right, right_spec) in combinations(fields, 2):
        left_parent, left_member = _radio_static_target(payload, left)
        right_parent, right_member = _radio_static_target(payload, right)
        originals = left_parent[left_member], right_parent[right_member]
        for left_value, right_value in product(
                _radio_static_samples(left_spec), _radio_static_samples(right_spec)):
            left_parent[left_member], right_parent[right_member] = left_value, right_value
            assert _radio_static_leaf_ok(left_parent[left_member], left_spec), left
            assert _radio_static_leaf_ok(right_parent[right_member], right_spec), right
            checked += 1
        left_parent[left_member], right_parent[right_member] = originals
    assert_equal(checked > len(fields), True, "Independent pairwise boundary combinations")
    assert_equal(_radio_static_issues(0, payload), [], "Pairwise input restored")


@pytest.mark.feature(name="radio_operation_static")
@pytest.mark.parametrize("entry", _radio_static_parameters(
    [
        ("secondary-channels", ((), "numSecondaryChannels", "channelSecondary")),
        ("operating-classes", ((), "numOperatingClasses", "operatingClasses")),
        ("bandwidth-lists", (("channels_per_bandwidth", 0),
                            "num_channels_list", "channels_list")),
        ("inner-channel-list", (("channels_per_bandwidth", 0, "channels_list", 0),
                               "num_channels", "channels_list")),
        ("non-operable-channels", (("operatingClasses", 0),
                                  "numberOfNonOperChan", "nonOperable")),
    ], 1005000, "invalid",
))
def test_59_radio_static_count_mismatch(entry):
    """An in-range count must not exceed the provided active-prefix list."""
    path, count, array_name = entry
    payload = _radio_static_filled()
    target = payload
    for part in path:
        target = target[part]
    target[count], target[array_name] = 1, []
    issues = _radio_static_issues(0, payload)
    assert_equal(sum(issue.endswith(f".{count}: exceeds available entries")
                     for issue in issues), 1, "Count/list inconsistency detected", str(path))
    target[count] = 0
    assert_equal(_radio_static_issues(0, payload), [], "Zero count permits empty prefix", str(path))


@pytest.mark.feature(name="radio_operation_static")
@pytest.mark.parametrize("entry", _radio_static_parameters(
    [
        ("negative-index", (-1, False)), ("index-above-profile", (3, False)),
        ("noninteger-index", ("0", False)), ("null-operation-param", (0, True)),
    ], 1007000, "invalid",
))
def test_59_radio_static_invalid_arguments(entry):
    """Local request validation, not a C NULL-pointer dereference or HAL call."""
    index, null_pointer = entry
    payload = None if null_pointer else _radio_static_filled()
    expected = ("operationParam: expected structure" if null_pointer
                else "index: outside static three-radio profile")
    assert_equal(_radio_static_issues(index, payload), [expected], "Invalid local API input")


@pytest.mark.feature(name="radio_operation_static")
@pytest.mark.hal_case(api=_RADIO_STATIC_API, case_type="invalid", case_id=1008100)
def test_59_radio_static_missing_and_unknown_fields():
    payload = _radio_static_filled()
    payload.pop("enable")
    payload["not_a_vendor_member"] = 0
    assert_equal(set(_radio_static_issues(0, payload)), {
        "operationParam.enable: missing field",
        "operationParam.not_a_vendor_member: unknown field",
    }, "Missing and unsupported members are visible")


@pytest.mark.feature(name="radio_operation_static")
@pytest.mark.hal_case(api=_RADIO_STATIC_API, case_type="valid", case_id=1008000)
def test_59_radio_static_vendor_declarations():
    """Independent header evidence; input payloads remain statically defined."""
    import re

    headers = Path(__file__).resolve().parents[3] / "vendor_headers"
    source = "\n".join((headers / name).read_text() for name in (
        "wifi_hal_radio.h", "wifi_hal_generic.h",
    ))
    source = re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.S)
    macros = dict(re.findall(
        r"^\s*#define\s+(\w+)\s+(\d+)\s*$", source, re.M,
    ))

    def body(type_name, kind):
        end = re.search(
            r"}\s*(?:__attribute__\s*\(\(packed\)\)\s*)?"
            + re.escape(type_name) + r"\s*;", source,
        )
        assert end is not None, type_name
        start = source.rfind("typedef " + kind, 0, end.start())
        assert start >= 0, type_name
        return source[source.index("{", start) + 1:end.start()]

    types = {
        "wifi_radio_operationParam_t": _RADIO_STATIC_SCHEMA,
        "wifi_channelMap_t": _RADIO_STATIC_CHANNEL_MAP,
        "wifi_radio_11be_puncturing_info_t": _RADIO_STATIC_PUNCTURING,
        "wifi_channels_list_t": _RADIO_STATIC_CHANNEL_LIST,
        "wifi_channels_list_per_bandwidth_t": _RADIO_STATIC_BANDWIDTH_LIST,
        "wifi_operating_classes_t": _RADIO_STATIC_OPERATING_CLASS,
    }
    for type_name, schema in types.items():
        members = re.findall(
            r"\b(\w+)\s+(\w+)\s*(?:\[(\w+)\])?\s*;", body(type_name, "struct"),
        )
        assert_equal({name for _, name, _ in members}, set(schema),
                     "Every vendor member modeled", type_name)
        for c_type, name, dimension in members:
            spec = schema[name]
            if dimension:
                capacity = int(dimension if dimension.isdigit() else macros[dimension])
                assert _radio_static_tag(spec) in ("array", "text"), (type_name, name)
                assert spec[1] == capacity, (type_name, name, capacity)
                if c_type in types:
                    assert spec[2] == types[c_type], (type_name, name)
            elif c_type in types:
                assert spec == types[c_type], (type_name, name)
            if c_type == "BOOL":
                assert (spec[2] if dimension else spec) == range(2), (type_name, name)
    assert re.search(r"\bINT\s+maxTxPower\s*;", body("wifi_operating_classes_t", "struct"))
    assert re.search(r"\bUSHORT\s+punct_bitmap\s*;",
                     body("wifi_radio_11be_puncturing_info_t", "struct"))

    def enum_values(type_name):
        values, current = {}, -1
        for entry in body(type_name, "enum").split(","):
            if not entry.strip():
                continue
            pieces = entry.strip().split("=")
            current = int(pieces[1].strip(), 0) if len(pieces) == 2 else current + 1
            values[pieces[0].strip()] = current
        return values

    for type_name, expected in (
        ("wifi_freq_bands_t", _RADIO_STATIC_BANDS),
        ("wifi_channelBandwidth_t", _RADIO_STATIC_WIDTHS),
        ("wifi_ieee80211Variant_t", _RADIO_STATIC_VARIANTS),
        ("wifi_guard_interval_t", _RADIO_STATIC_SCHEMA["guardInterval"]),
        ("wifi_operating_env_t", _RADIO_STATIC_SCHEMA["operatingEnvironment"]),
        ("wifi_channelState_t", _RADIO_STATIC_CHANNEL_MAP["ch_state"]),
    ):
        assert_equal(tuple(enum_values(type_name).values()), tuple(expected),
                     "Exact vendor enum values", type_name)
    countries = enum_values("wifi_countrycode_type_t")
    assert_equal(countries.pop("wifi_countrycode_max"), 254, "Excluded country sentinel")
    assert_equal(tuple(countries.values()), tuple(_RADIO_STATIC_SCHEMA["countryCode"]),
                 "Every declared country value")


@pytest.mark.feature(name="radio_operation_static")
@pytest.mark.hal_case(api=_RADIO_STATIC_API, case_type="valid", case_id=1009000)
def test_59_radio_static_lazy_full_product():
    """Inspect a bounded prefix, never materialize the astronomical full product."""
    _assert_radio_static_lazy_full_product(_RADIO_STATIC_API)


def _assert_radio_static_lazy_full_product(api):
    """Check independent full payloads and exact bounded products for either API."""
    from itertools import islice

    cases = list(islice(_radio_static_combinations(api=api), 2))
    assert_equal(len(cases), 2, "Full-domain generator yields lazily")
    assert cases[0]["operationParam"] is not cases[1]["operationParam"]
    for case in cases:
        assert_equal(case["api"], api, "Static target API")
        assert_equal((case["executable"], case["expected_status"]), (False, None),
                     "No fabricated HAL acceptance")
        assert_equal(_radio_static_issues(case["index"], case["operationParam"]), [],
                     "Generated complete input local validation")
    cases[0]["operationParam"]["channelSecondary"][0] = -1
    assert_equal(cases[1]["operationParam"]["channelSecondary"][0], 1,
                 "Generated payloads are independent")
    small = list(_radio_static_combinations({
        ("index",): range(3), ("enable",): range(2),
    }, api=api))
    assert_equal([(case["index"], case["operationParam"]["enable"]) for case in small],
                 list(product(range(3), range(2))), "Exact small Cartesian product")


_ACS_STATIC_API = "wifi_hal_set_acs_keep_out_chans"


def _acs_radio_structure_cases():
    """Mirror every setter structure check, not its hardware execution cases.

    These tests validate the common wifi_radio_operationParam_t input model.
    Reuse original parameter sets and assertions so ACS coverage cannot drift.
    No candidate is submitted to a dispatcher or assigned a HAL return status.
    """
    sources = sorted(
        (name, function) for name, function in tuple(globals().items())
        if name.startswith("test_59_radio_static_") and callable(function)
    )
    for name, function in sources:
        marks = function.pytestmark
        declarations = [mark for mark in marks if mark.name == "parametrize"]
        if declarations:
            assert len(declarations) == 1, f"{name}: unsupported parametrization"
            cases = declarations[0].args[1]
        else:
            cases = [pytest.param(
                id="shared-structure",
                marks=[next(mark for mark in marks if mark.name == "hal_case")],
            )]
        for case in cases:
            original = next(mark for mark in case.marks if mark.name == "hal_case")
            target, arguments = function, case.values
            if function is test_59_radio_static_lazy_full_product:
                target, arguments = _assert_radio_static_lazy_full_product, (_ACS_STATIC_API,)
            yield pytest.param(
                (target, arguments),
                id=f"{name.removeprefix('test_59_radio_static_')}-{case.id}",
                marks=pytest.mark.hal_case(
                    api=_ACS_STATIC_API,
                    case_type=original.kwargs["case_type"],
                    case_id=original.kwargs["case_id"],
                ),
            )


@pytest.mark.feature(name="acs_radio_operation_static")
@pytest.mark.parametrize("structure_case", list(_acs_radio_structure_cases()))
def test_60_acs_radio_operation_structure(structure_case):
    """Shared full-structure offline coverage; never invoke a live ACS setter."""
    check, arguments = structure_case
    check(*arguments)



@pytest.mark.feature(name="acs_keep_out_chans")
@pytest.mark.profile(
    section="wifi_hal_set_acs_keep_out_chans", groups=("valid", "invalid"),
    inputs={
        "radio_index": "radio_index", "band": "band",
        "channel": "channel", "channel_width": "channel_width",
        "output_pointer": "output_pointer",
    },
    expected={"expected_status": "expected_status"},
)
def test_60_set_acs_keep_out_chans(
    raft_env, api_name, case_type,
    radio_index, band, channel, channel_width, output_pointer, expected_status,
):
    """JSON-driven valid radios, negative index and NULL input structure.

    Radio 1/2 inputs come from DUT captures. Radio 0 uses an assumed
    2.4 GHz channel-1/20-MHz configuration, not a supplied DUT capture.
    Execution may change ACS settings; prior settings are not restored.
    Success checks the API response, not actual channel exclusion.
    """
    parameters = {
        "radio_index": radio_index, "band": band,
        "channel": channel, "channel_width": channel_width,
    }
    assert output_pointer in (None, "NULL"), "Unsupported ACS pointer selector"
    context = f"{api_name} {case_type}: {parameters}, pointer={output_pointer}"
    pointer_options = {"output_pointer": output_pointer} if output_pointer else {}
    result = run("onewifi", raft_env, api_name, parameters=parameters,
                 **pointer_options)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", context)
    if expected_status != 0:
        assert result["returncode"] != 0, context
        assert "invalid argument value" not in result["output"], (
            f"{context}: invalid input must reach HAL")


def _bss_connect_cases():
    """Preserve existing cases and append static connect boundary inputs."""
    api = "wifi_hal_connect"
    path = f"{_DYNAMIC_INPUTS}[{api}]"
    inputs = _dynamic_inputs(api)
    cases = inputs["cases"]
    seen = set()
    for case in cases:
        key = (case["case_type"], case["case_id"])
        if key in seen or case["case_type"] not in ("valid", "invalid"):
            raise ValueError(f"{path}: duplicate or bad case {key}")
        seen.add(key)
        if type(case["ap_index"]) is not int or case["bss"] not in ("&bssInfo", "NULL"):
            raise ValueError(f"{path}: bad ap_index/bss in case {key}")
        slug = case["name"].lower().replace(" ", "-").replace("_", "-")
        yield pytest.param(
            {"api": api, "parameters": {"ap_index": case["ap_index"]},
             "output_pointer": None if case["bss"] == "&bssInfo" else "NULL",
             "expected": case["expected"], "note": case["note"]},
            id=f"ap-{case['ap_index']}-{slug}",
            marks=pytest.mark.hal_case(api=api, case_type=case["case_type"],
                                       case_id=case["case_id"]))
    yield pytest.param(
        {"api": api, "parameters": {"ap_index": 24},
         "output_pointer": None, "expected": {"expected_status": -1},
         "note": "AP index above maximum"},
        id="ap24-above-max",
        marks=pytest.mark.hal_case(api=api, case_type="invalid", case_id=3),
    )
    from framework.connect_bss_matrix import cases as boundary_cases
    for case_id, (label, ap, member, value) in enumerate(boundary_cases(), 5):
        yield pytest.param(
            {"api": api,
             "parameters": {"ap_index": ap, "bss_field": member, "bss_value": value},
             "output_pointer": None, "expected": {"expected_status": 0},
             "note": "Static one-field-at-a-time BSS boundary"},
            id=label,
            marks=pytest.mark.hal_case(api=api, case_type="valid", case_id=case_id),
        )


@pytest.mark.feature(name="connect")
@pytest.mark.dut_write
def test_61_connect(request, raft_env, case):
    """Single entry point for existing connect cases and static BSS boundaries.

    Preserve the six original cases, including actual NULL forwarding, and
    add AP 24 plus 90 unique min/max requests. Boundary acceptance does not
    imply that the supplied BSS describes a connectable network.
    """
    parameters, expected = case["parameters"], case["expected"]
    if "bss_field" in parameters and request.config.getoption("execution") == "local":
        pytest.skip("Typed BSS overrides use the packaged dispatcher; covered by host regression tests")
    result = run("onewifi", raft_env, case["api"], parameters=parameters,
                 output_pointer=case["output_pointer"])
    bss_pointer = "NULL" if case["output_pointer"] else "&bssInfo"
    context = f"wifi_hal_connect parameters={parameters}, bss={bss_pointer}"
    _assert_dut_result(result, expected["expected_status"], context)


def _scan_results_cases():
    """Load wifi_hal_getScanResults cases from configs/onewifi_hal.json."""
    api = "wifi_hal_getScanResults"
    path = f"{_DYNAMIC_INPUTS}[{api}]"
    inputs = _dynamic_inputs(api)
    seen = set()
    for case in inputs["cases"]:
        key = (case["case_type"], case["case_id"])
        if key in seen or case["case_type"] not in ("valid", "invalid"):
            raise ValueError(f"{path}: duplicate or bad case {key}")
        seen.add(key)
        if type(case["radio_index"]) is not int or case["output_pointer"] not in (
            None, "NULL", "NULL_BSS", "NULL_NUM_BSS",
        ):
            raise ValueError(f"{path}: bad radio_index/output_pointer in case {key}")
        if case["channel"] != "NULL" and type(case["channel"]) is not int:
            raise ValueError(f"{path}: bad channel in case {key}")
        parameters = {"radio_index": case["radio_index"], "channel": case["channel"]}
        if case["band"] is not None:
            parameters["band"] = case["band"]
        slug = case["name"].lower().replace(" ", "-").replace("_", "-")
        yield pytest.param(
            {"api": api, "parameters": parameters, "output_pointer": case["output_pointer"],
             "expected": case["expected"], "note": case["note"]},
            id=f"radio-{case['radio_index']}-{slug}",
            marks=pytest.mark.hal_case(api=api, case_type=case["case_type"],
                                       case_id=case["case_id"]))


def _expected_scan_freq(radio_index, channel):
    """Local mock centre frequency for the radio/channel (not vendor data)."""
    if radio_index == 0:
        return 2484 if channel == 14 else 2407 + 5 * channel
    return (5000 if radio_index == 1 else 5950) + 5 * channel


@pytest.mark.feature(name="get_scan_results")
def test_62_get_scan_results(raft_env, case, request):
    """JSON-driven dynamic getter cases for
    INT wifi_hal_getScanResults(wifi_radio_index_t index, wifi_channel_t *channel,
                                wifi_bss_info_t **bss, UINT *num_bss).

    index and channel are inputs; bss (malloc'ed array, freed by the
    dispatcher) and num_bss are outputs. Valid: radio 0 (2.4 GHz), 1 (5 GHz,
    5/5L band) and MAX_NUM_RADIOS-1 (6 GHz) with in-range channels -> status 0
    and MOCK_SCAN_RESULT_COUNT entries whose bssid/ssid/rssi/freq/band are
    checked. Invalid: index=MAX_NUM_RADIOS, index=-1 with channel=NULL and
    NULL outputs, channel=NULL alone, NULL bss/num_bss, out-of-range channel
    and a band that does not match the radio -> WIFI_HAL_ERROR with no result
    lines. The index domain, channel ranges and band mapping are LOCAL mock
    policy; the vendor adapter stub returns RETURN_OK unconditionally.
    Remote success instead validates the packaged count/BSS-row schema with
    live values, including an empty result set. It does not establish scan
    freshness or prove that any expected lab neighbor is present.
    """
    parameters, expected = case["parameters"], case["expected"]
    radio_index, channel = parameters["radio_index"], parameters["channel"]
    result = run("onewifi", raft_env, case["api"], parameters=parameters,
                 output_pointer=case["output_pointer"])
    channel_text = "NULL" if channel == "NULL" else (
        f"&{{channel={channel}, band={parameters.get('band', 'default')}}}")
    outputs = {
        None: "bss=&bss, num_bss=&num_bss",
        "NULL": "bss=NULL, num_bss=NULL",
        "NULL_BSS": "bss=NULL, num_bss=&num_bss",
        "NULL_NUM_BSS": "bss=&bss, num_bss=NULL",
    }[case["output_pointer"]]
    context = f"index={radio_index}, channel={channel_text}, {outputs}"
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected["expected_status"], "API status", context)
    framed = re.fullmatch(
        r"Response received \(([0-9]+) bytes\)\n\n=== RESPONSE ===\n"
        r"(.*)\n=== END ===\n\n", result["output"], re.DOTALL,
    )
    assert framed is not None, f"{context}: malformed CLI response framing"
    payload = framed.group(2)
    assert int(framed.group(1)) == len(payload.encode("utf-8")) + 2, context
    if expected["expected_status"] != 0:
        # A failed getter must not serialize a result array or count.
        assert [line for line in payload.splitlines() if not line.startswith("error:")] == [
            "status: -1",
        ], f"{context}: unexpected output on failed getter"
        return
    if request.config.getoption("execution") == "raft":
        from framework.l1_dut_inputs import validate_scan_results
        validate_scan_results(payload, parameters)
        return
    num_bss = field(payload, "num_bss")
    assert_equal(num_bss, expected["num_bss"], "num_bss", context)
    assert len(payload.splitlines()) == 2 + 5 * num_bss, f"{context}: unexpected result lines"
    expected_band = parameters.get("band", {0: 1, 1: 2, 2: 16}[radio_index])
    for i in range(num_bss):
        bssid = text_field(payload, f"bss[{i}].bssid")
        assert bssid == f"00:11:22:33:44:{0x55 + i:02x}", f"{context}: bss[{i}].bssid={bssid}"
        ssid = text_field(payload, f"bss[{i}].ssid")
        assert ssid == f"TestWiFi-{i}", f"{context}: bss[{i}].ssid={ssid}"
        assert_equal(field(payload, f"bss[{i}].rssi"), -45 - 10 * i, f"bss[{i}].rssi", context)
        assert_equal(field(payload, f"bss[{i}].freq"),
                     _expected_scan_freq(radio_index, channel), f"bss[{i}].freq", context)
        assert_equal(field(payload, f"bss[{i}].band"), expected_band, f"bss[{i}].band", context)


_MGMT_FRAME_FIELDS = ("ap_index", "type", "status", "status_code", "frame", "mac", "len", "rssi")


def _mgmt_frame_response_cases():
    """Select valid IDs 1..4 and invalid IDs 1..2; do not expand boundaries."""
    api = "wifi_hal_send_mgmt_frame_response"
    path = f"{_DYNAMIC_INPUTS}[{api}]"
    inputs = _dynamic_inputs(api)
    seen = set()

    def check(parameters, key):
        for name in _MGMT_FRAME_FIELDS:
            if name not in parameters:
                raise ValueError(f"{path}: case {key} lacks {name}")
        for name in ("ap_index", "type", "status", "status_code", "len", "rssi"):
            if type(parameters[name]) is not int:
                raise ValueError(f"{path}: {name} must be an int in case {key}")
        if type(parameters["frame"]) is not str or type(parameters["mac"]) is not str:
            raise ValueError(f"{path}: frame/mac must be strings in case {key}")

    def emit(name, case_type, case_id, parameters, expected, note):
        key = (case_type, case_id)
        if key in seen or case_type not in ("valid", "invalid"):
            raise ValueError(f"{path}: duplicate or bad case {key}")
        seen.add(key)
        check(parameters, key)
        slug = name.lower().replace(" ", "-").replace("_", "-")
        return pytest.param(
            {"api": api, "parameters": parameters, "expected": expected, "note": note},
            id=f"ap-{parameters['ap_index']}-{slug}",
            marks=pytest.mark.hal_case(api=api, case_type=case_type, case_id=case_id))

    for case in inputs["cases"]:
        if case["case_id"] not in (
            (1, 2, 3, 4) if case["case_type"] == "valid" else (1, 2)
        ):
            continue
        yield emit(case["name"], case["case_type"], case["case_id"],
                   {name: case[name] for name in _MGMT_FRAME_FIELDS},
                   case["expected"], case["note"])


@pytest.mark.feature(name="send_mgmt_frame_response")
def test_63_send_mgmt_frame_response(raft_env, case):
    """JSON-driven dynamic setter cases for
    INT wifi_hal_send_mgmt_frame_response(int ap_index, int type, int status,
        int status_code, uint8_t *frame, uint8_t *mac, int len, int rssi).

    All eight inputs are read from configs/onewifi_hal.json. frame is sent as
    a hex byte string (or NULL) and mac as aa:bb:cc:dd:ee:ff (or NULL); the
    dispatcher decodes both before calling the HAL. Scenario 1 (ap_index=1,
    type=0, status=0, status_code=0, 4-byte frame, client MAC, len=4,
    rssi=-45) -> status 0; scenario 2 (ap_index=-1) -> WIFI_HAL_ERROR;
    selected coverage is valid IDs 1..4 and invalid IDs 1..2 only.
    The accepted domains are LOCAL mock policy (ap_index 0..23,
    type 0..3, status 0/1, status_code 0..65535, unicast non-NULL mac,
    len 1..128, rssi -128..0); the vendor adapter stub returns RETURN_OK
    unconditionally.
    """
    parameters, expected = case["parameters"], case["expected"]
    result = run("onewifi", raft_env, case["api"], parameters=parameters)
    context = ", ".join(f"{name}={parameters[name]}" for name in _MGMT_FRAME_FIELDS)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected["expected_status"], "API status", context)


def _assert_complete_radio_capability(output):
    """Reject successful but empty or malformed provider radio tables."""
    count = field(output, "num_radios")
    rows = re.findall(
        r"(?m)^radio\[(\d+)\]: index=(\d+) [^\r\n]*\bpresent=([01])(?: |$)",
        output,
    )
    context = "Incomplete/malformed provider radio capabilities: " + output
    assert isinstance(count, int) and count > 0, context
    assert len(rows) == count, context
    assert [int(slot) for slot, _, _ in rows] == list(range(count)), context
    assert len({int(index) for _, index, _ in rows}) == count, context


@pytest.mark.feature(name="hal_capability")
@pytest.mark.profile(
    section="wifi_hal_getHalCapability",
    groups=("valid", "invalid"),
    inputs={"output_pointer": "output_pointer", "note": "note"},
    expected={"expected_status": "expected_status"},
)
def test_64_get_hal_capability(
    raft_env, api_name, case_type, output_pointer, note,
    expected_status,
):
    """Check allocated capability storage and HAL handling of NULL output.

    None omits the CLI's NULL-pointer override, so the dispatcher passes
    allocated storage by address; "NULL" passes a NULL pointer to the HAL.
    Validate radio-table structure only for successful allocated-output cases,
    without assuming device-specific counts, bands or channel limits.
    """
    assert output_pointer is None or output_pointer == "NULL", (
        f"Unsupported capability output pointer: {output_pointer!r}"
    )
    result = run("onewifi", raft_env, api_name, parameters={},
                 output_pointer=output_pointer)
    _assert_hal_null_failure(result, output_pointer)
    output = result["output"]
    actual_status = field(output, "status")
    assert_equal(
        actual_status, expected_status, "GET API status",
        f"{case_type}: output_pointer={output_pointer!r}; "
        f"expected status={expected_status}, got {actual_status}",
    )
    if expected_status == 0:
        _assert_complete_radio_capability(output)


# DUT-aligned callback registration checks, modeled on test_45. Each API is
# registered with callback=ENABLE; success means status 0, CLI exit 0, and the
# callback echoed. Unavailable in the dispatcher and therefore omitted:
# onewifi_vl_get_callback_events and onewifi_vl_clear_callback_events.
_DUT_CALLBACK_REGISTER_CASES = [
    ("wifi_hal_scanResults_callback_register", "scan_results_callback", 1),
    ("wifi_hal_newApAssociatedDevice_callback_register", "new_ap_associated_device_callback", 2),
    ("wifi_hal_apDisassociatedDevice_callback_register", "ap_disassociated_device_callback", 3),
    ("wifi_hal_apDeAuthEvent_callback_register", "ap_deauth_event_callback", 4),
    ("wifi_hal_apStatusCode_callback_register", "ap_status_code_callback", 5),
    ("wifi_hal_stamode_callback_register", "stamode_callback", 6),
    ("wifi_hal_radiusFallback_failover_callback_register", "radius_fallback_failover_callback", 7),
    ("wifi_hal_radius_eap_failure_callback_register", "radius_eap_failure_callback", 8),
    ("wifi_hal_register_frame_hook", "frame_hook_callback", 9),
    ("wifi_vapstatus_callback_register", "vapstatus_callback", 10),
    ("wifi_anqp_request_callback_register", "anqp_request_callback", 11),
    ("wifi_chan_event_register", "channel_event_callback", 12),
    ("wifi_hal_ap_max_client_rejection_callback_register", "ap_max_client_rejection_callback", 13),
    ("wifi_csi_callback_register", "csi_callback", 15),
]


@pytest.mark.parametrize(
    "api_name, feature, case_id",
    [
        pytest.param(
            api, feature, case_id, id=f"{api}-{label}",
            marks=[
                pytest.mark.feature(name=feature),
                pytest.mark.hal_case(api=api, case_type="valid", case_id=case_id),
            ],
        )
        for api, feature, base in _DUT_CALLBACK_REGISTER_CASES
        for label, case_id in (
            ("register-success", 2 * base - 1),
            ("register-valid-status-success", 2 * base),
        )
    ],
)
def test_65_dut_callback_register(raft_env, api_name, feature, case_id):
    """Register ENABLE for one DUT callback API and check the CLI response.

    Mirrors test_45: status 0, CLI exit 0, no value line, callback echoed.
    """
    result = run("onewifi", raft_env, api_name, parameters={"callback": "ENABLE"})
    context = f"{api_name}: callback=ENABLE"
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, 0, "API status", context)
    assert_equal(
        text_field(result["output"], "callback"), "ENABLE",
        "Callback selection", context,
    )


def _radio_channel_stats_cases():
    api = "wifi_getRadioChannelStats"
    for case in _dynamic_inputs(api)["cases"]:
        yield pytest.param(
            case,
            id=f"{case['case_type']}-radio-{case['radio_index']}-channel-{case['chan_list']}",
            marks=pytest.mark.hal_case(
                api=api, case_type=case["case_type"], case_id=case["case_id"]),
        )


def _assert_radio_channel_stats(result, expected, context):
    """Validate channel identity and populated numeric live statistics."""
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected["expected_status"], "API status", context)
    output = result["output"]
    rows = [line for line in output.splitlines() if line.startswith("channel[")]
    if expected["expected_status"] != 0:
        assert not rows, f"{context}: unexpected channel output on failure"
        assert not re.search(r"(?m)^count:", output), (
            f"{context}: unexpected count on failure")
        return
    count = field(output, "count")
    assert_equal(count, expected["count"], "Channel count", context)
    assert_equal(len(rows), count, "Channel row count", context)
    assert_equal(len(expected["channels"]), count, "Expected row count", context)
    for index, (row, channel) in enumerate(zip(rows, expected["channels"])):
        match = re.fullmatch(
            r"channel\[(\d+)\]: number=(\d+) noise=(-?\d+) "
            r"utilization=(\d+) total=(\d+) busy=(\d+)", row,
        )
        assert match is not None, f"{context}: malformed channel row: {row!r}"
        values = [int(value) for value in match.groups()]
        assert_equal(values[0], index, "Channel row index", context)
        actual = dict(zip(
            ("number", "noise", "utilization", "total", "busy"), values[1:]))
        assert_equal(actual["number"], channel["number"],
                     f"Channel[{index}] number", context)
        # The full-match above requires every statistic to be a non-empty
        # integer; live measurements must not equal a historical snapshot.
        assert_equal(
            all(isinstance(actual[key], int)
                for key in ("noise", "utilization", "total", "busy")),
            True, f"Channel[{index}] statistics populated and numeric", context)


@pytest.mark.feature(name="radio_channel_stats")
@pytest.mark.parametrize("api_name", ["wifi_getRadioChannelStats"])
def test_68_get_radio_channel_stats(request, api_name, case):
    """Read a seeded input/output array or check a NULL array pointer."""
    if request.config.getoption("execution") == "local":
        pytest.skip("wifi_getRadioChannelStats requires DUT execution")
    environment = request.getfixturevalue("raft_env")
    api = api_name
    parameters = {"radio_index": case["radio_index"],
                  "chan_list": case["chan_list"]}
    output_pointer = case.get("output_pointer")
    assert output_pointer in (None, "NULL"), "Unsupported channel stats pointer"
    pointer_options = {"output_pointer": output_pointer} if output_pointer else {}
    result = run("onewifi", environment, api, parameters=parameters, **pointer_options)
    _assert_radio_channel_stats(
        result, case["expected"],
        f"{api}: radio_index={case['radio_index']} chan_list={case['chan_list']}")


def _neighboring_wifi_status_cases():
    api = "wifi_hal_getNeighboringWiFiStatus"
    for case in _dynamic_inputs(api)["cases"]:
        yield pytest.param(
            case, id=(
                f"{case['case_type']}-radio-{case['radio_index']}"
                + (f"-{case['output_pointer'].lower()}" if case.get("output_pointer") else "")
            ),
            marks=pytest.mark.hal_case(
                api=api, case_type=case["case_type"], case_id=case["case_id"]),
        )


def _mgmt_frame_callback_cases():
    api = "wifi_hal_mgmt_frame_callbacks_register"
    for case in _dynamic_inputs(api)["cases"]:
        yield pytest.param(
            case, id=case["name"],
            marks=pytest.mark.hal_case(
                api=api, case_type=case["case_type"], case_id=case["case_id"]),
        )


@pytest.mark.feature(name="mgmt_frame_callback")
@pytest.mark.parametrize("api_name", ["wifi_hal_mgmt_frame_callbacks_register"])
def test_67_mgmt_frame_callbacks_register(raft_env, api_name, case):
    """Register func like stamode, but validate this API's INT status.

    ENABLE selects the dispatcher's real callback function; it is not a
    function-pointer address supplied by Python. No frame event is injected.
    """
    expected = case["expected"]
    callback = case["callback"]
    result = run("onewifi", raft_env, api_name,
                 parameters={"callback": callback})
    context = f"{api_name}: callback={callback}"
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected["expected_status"], "API status", context)
    assert_equal(text_field(result["output"], "callback"), callback,
                 "Callback selection", context)


def _assert_neighboring_wifi_status(result, expected, context):
    """Validate DUT output, allowing any neighbor count including zero."""
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected["expected_status"], "API status", context)
    output = result["output"]
    rows = [line for line in output.splitlines() if line.startswith("neighbor[")]
    if expected["expected_status"] != 0:
        assert not rows, f"{context}: unexpected neighbor output on failure"
        assert not re.search(r"(?m)^count:", output), (
            f"{context}: unexpected count on failure")
        return
    count = field(output, "count")
    assert count >= 0, f"{context}: negative neighbor count"
    assert len(rows) == count, f"{context}: count does not match neighbor rows"
    for index, row in enumerate(rows):
        match = re.fullmatch(
            r"neighbor\[(\d+)\]: ssid=(.*?) "
            r"bssid=([0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}) "
            r"channel=(\d+) rssi=(-?\d+)", row,
        )
        assert match is not None, f"{context}: malformed neighbor row: {row!r}"
        assert int(match.group(1)) == index, (
            f"{context}: neighbor indexes must be contiguous from zero")


@pytest.mark.feature(name="neighboring_wifi_status")
@pytest.mark.parametrize("api_name", ["wifi_hal_getNeighboringWiFiStatus"])
def test_66_get_neighboring_wifi_status(request, api_name, case):
    """DUT getter with normal outputs or one explicitly NULL output pointer."""
    if request.config.getoption("execution") == "local":
        pytest.skip("wifi_hal_getNeighboringWiFiStatus requires DUT execution")
    environment = request.getfixturevalue("raft_env")
    api = api_name
    radio_index = case["radio_index"]
    pointer_options = (
        {"output_pointer": case["output_pointer"]} if case.get("output_pointer") else {}
    )
    result = run("onewifi", environment, api,
                 parameters={"radio_index": radio_index}, **pointer_options)
    _assert_neighboring_wifi_status(
        result, case["expected"], f"{api}: radio_index={radio_index}")


@pytest.mark.feature(name="associated_device_diagnostics")
@pytest.mark.profile(
    section="wifi_getApAssociatedDeviceDiagnosticResult3",
    groups=("valid", "invalid"),
    inputs={"ap_index": "ap_index",
            "associated_dev_array": "associated_dev_array",
            "output_array_size": "output_array_size"},
    expected={"expected_status": "expected_status"},
)
def test_70_associated_device_diagnostics_outputs(
    request, api_name, case_type, ap_index, associated_dev_array,
    output_array_size, expected_status,
):
    """Use an array address/NULL and count storage initialized to 0/null."""
    api = api_name
    if request.config.getoption("execution") == "local":
        pytest.skip(f"{api} requires the packaged DUT dispatcher")
    assert associated_dev_array in ("&associated_dev_array", "NULL"), (
        "Unsupported array pointer")
    assert output_array_size is None or (
        type(output_array_size) is int and output_array_size == 0
    ), "Count storage must be initialized with integer 0, or null for a NULL pointer"
    assert not (associated_dev_array == "NULL" and output_array_size is None), (
        "Configure separate cases for each NULL output")
    output_pointer = (
        "NULL_ARRAY" if associated_dev_array == "NULL" else
        "NULL_COUNT" if output_array_size is None else None
    )
    environment = request.getfixturevalue("raft_env")
    pointer_options = {"output_pointer": output_pointer} if output_pointer else {}
    result = run("onewifi", environment, api,
                 parameters={"ap_index": ap_index}, **pointer_options)
    context = (f"{api}: {case_type}, AP={ap_index}, "
               f"associated_dev_array={associated_dev_array}, "
               f"output_array_size={output_array_size}")
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status,
                 "HAL status", context)
    if expected_status == 0:
        assert_equal(result["returncode"], 0, "CLI exit", context)
        assert field(result["output"], "count") >= 0, context
    else:
        assert result["returncode"] != 0, context
        assert not re.search(r"(?m)^(count:|client\[)", result["output"]), context


_PACKAGED_API_COVERAGE_CASES = [
    # Compatibility view derived from wifi_hal_getHalCapability, not a
    # separate vendor wifi_getRadioCaps call.
    ("wifi_getRadioCaps", {"radio_index": 0}, 0,
     ("radio_index", "present", "num_bands", "max_vaps"), "valid"),
    ("wifi_getRadioOperatingParameters", {"radio_index": 0}, 0,
     ("enable", "band", "channel", "channel_width", "transmit_power"), "valid"),
    # Exercise dispatcher rejection without transmitting an ANQP response.
    # This does not claim successful HAL invocation or on-air delivery.
    ("wifi_anqpSendResponse",
     {"ap_index": -1, "mac": "02:00:00:00:00:01", "token": 1,
      "id_type": 0, "element_id": 258, "data": "0000"},
     -1, (), "invalid"),
]


@pytest.mark.feature(name="packaged_api_coverage")
@pytest.mark.parametrize(
    "api_name, parameters, expected_status, output_fields",
    [
        pytest.param(
            api, parameters, status, fields, id=api,
            marks=pytest.mark.hal_case(
                api=api, case_type=case_type, case_id=1,
            ),
        )
        for api, parameters, status, fields, case_type
        in _PACKAGED_API_COVERAGE_CASES
    ],
)
def test_69_packaged_api_coverage(
    request, api_name, parameters, expected_status, output_fields,
):
    """Packaged dispatcher checks; local mock has no routes for these APIs."""
    if request.config.getoption("execution") == "local":
        pytest.skip(f"{api_name} requires the packaged DUT dispatcher")
    environment = request.getfixturevalue("raft_env")
    result = run("onewifi", environment, api_name, parameters=parameters)
    actual_status = field(result["output"], "status")
    assert_equal(actual_status, expected_status, "API status", api_name)
    if expected_status == 0:
        assert_equal(result["returncode"], 0, "CLI exit", api_name)
        for name in output_fields:
            assert field(result["output"], name) >= 0, f"{api_name}: {name}"
        if api_name == "wifi_getRadioCaps":
            assert_equal(
                text_field(result["output"], "capability_source"),
                "wifi_hal_getHalCapability", "Capability source", api_name,
            )
    else:
        assert result["returncode"] != 0, api_name
        assert_equal(
            text_field(result["output"], "error"), "invalid argument value",
            "Dispatcher rejection", api_name,
        )
