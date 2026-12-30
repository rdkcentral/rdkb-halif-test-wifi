"""OneWiFi-owned defaults and registration for the shared controller."""
from dataclasses import replace
import pytest
from framework.core.configuration import make_component


def adapt_profile(profile):
    """Keep supported API metadata out of generic parametrization.

    Copy sections rather than mutating the source profile: remote execution
    reads remote_vap_maps directly from the JSON. Unknown keys remain visible
    to the strict shared validator.
    """
    from framework.onewifi_profile import normalize_profile

    profile = normalize_profile(profile)
    adapted = dict(profile)
    metadata = {
        "wifi_hal_post_init": {"api", "notes", "remote_vap_maps"},
        "wifi_hal_set_neighbor_report": {"_comment"},
    }
    for name, excluded in metadata.items():
        section = profile.get(name)
        if not isinstance(section, dict):
            continue
        adapted[name] = {
            key: value for key, value in section.items()
            if key not in excluded
        }
    # Generic L1 parametrization retains the five legacy fixture columns.
    # Full AP parameters are read from the original profile at execution time.
    section = adapted.get("wifi_hal_post_init")
    if isinstance(section, dict):
        extra_ap_fields = {
            "vap-map", "ssid", "enabled", "showSsid", "isolation",
            "wmm_enabled", "UAPSDEnabled", "mac_filter_enable",
            "mac_filter_mode", "security_mode", "encr", "mfp",
            "key_type", "passphrase",
        }
        for group_name in ("valid", "invalid"):
            group = section.get(group_name)
            if not isinstance(group, dict) or not isinstance(group.get("cases"), list):
                continue
            section[group_name] = {
                **group,
                "cases": [
                    {**case, "parameters": {
                        key: value for key, value in case["parameters"].items()
                        if key not in extra_ap_fields
                    }} if isinstance(case, dict)
                    and isinstance(case.get("parameters"), dict) else case
                    for case in group["cases"]
                ],
            }
    capability = profile.get("wifi_hal_getHalCapability")
    if isinstance(capability, dict) and "cases" in capability:
        section = {"columns": ["output_pointer", "note"]}
        for group_name in ("valid", "invalid"):
            section[group_name] = {
                "expected_status": 0 if group_name == "valid" else -1,
                "cases": [
                    {
                        "Case_ID": case["case_id"],
                        "parameters": {
                            "output_pointer": case["output_pointer"],
                            "note": case["note"],
                        },
                        "expected": case["expected"],
                    }
                    for case in capability["cases"]
                    if case["case_type"] == group_name
                ],
            }
        adapted["wifi_hal_getHalCapability"] = section
    return adapted


def create_component(controller_root):
    component = make_component(
        "onewifi", controller_root, selector="--onewifi-api",
        # Check the dispatcher, not radio capabilities, before lifecycle tests.
        # The existing "list" request performs no HAL initialization.
        magic=0x57564c31, readiness_api="list",
        options={"default_levels": ("all",),
                 "prepare_apis": ("wifi_hal_pre_init", "wifi_hal_init"),
                 "preparation_policy": preparation_policy,
                 "sensitive_output": {
            api: ["value"] for api in (
                "nvram_get_current_password", "nvram_get_default_password",
                "wifi_hal_get_default_keypassphrase", "wifi_hal_get_default_radius_key",
            )
        }},
    )
    return replace(component, profile_adapter=adapt_profile)


def preparation_policy(items):
    """Use pre-init then init before every selection, including filtered L1.

    Returning None retains the ordered component preparation defaults.
    No capabilities or VAP-map getter is used as a preparation validator.
    """
    return None


def pytest_addoption(parser):
    parser.addoption("--execution", choices=("raft",), default="raft",
                     help="OneWiFi uses the shared real-DUT RAFT transport")
    parser.addoption("--allow-dut-post-init", action="store_true", default=False,
                     help="Allow OneWiFi lifecycle calls on a dedicated DUT")


# Reviewed L1 implementations issue getters only, without client/setup mutations.
# Do not infer safety from API spelling: getter scenarios may configure clients.
READ_ONLY_L1_TESTS = frozenset({
    "test_28_get_ap_management_frame_power_control",
    "test_62_get_scan_results",
    "test_64_get_hal_capability",
    "test_68_get_radio_channel_stats",
    "test_66_get_neighboring_wifi_status",
})


def requires_dut_write(test_name, level):
    """Unknown/new scenarios fail closed until their full call path is reviewed."""
    return level != "L1" or test_name not in READ_ONLY_L1_TESTS


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    from framework.core.core import component_of, level_of

    def lifecycle_order(item):
        if component_of(item) == "onewifi" and level_of(item) in ("L1", "L2"):
            case = item.get_closest_marker("hal_case")
            if case is not None and case.kwargs.get("case_type") == "valid":
                return {
                    "wifi_hal_pre_init": 0,
                    "wifi_hal_init": 1,
                }.get(case.kwargs.get("api"), 2)
        return 2

    # Stable sorting leaves all remaining cases in their original order.
    # Reorder only collected cases; shared selection still applies API filters.
    items.sort(key=lifecycle_order)
    for item in items:
        if component_of(item) != "onewifi":
            continue
        name = getattr(item, "originalname", None) or item.name.split("[", 1)[0]
        if requires_dut_write(name, level_of(item)):
            item.add_marker(pytest.mark.dut_write)


@pytest.fixture(autouse=True)
def validate_onewifi_l2_setters(request, record_property):
    from framework.core.core import component_of, level_of
    if component_of(request.node) != "onewifi" or level_of(request.node) != "L2":
        yield
        return
    from framework.raft.execution import validate_calls
    from framework.l2_validation import validator
    with validate_calls(validator(record_property)):
        yield
