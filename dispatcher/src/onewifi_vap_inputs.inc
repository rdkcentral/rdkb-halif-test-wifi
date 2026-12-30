/* Optional operational AP inputs shared by post_init and createVAP.
 * Included after api_args, number(), parse_hex_bytes() and copy_text().
 * No pointers, synthetic nested structures, or getter-only BSSID overrides.
 */
static int apply_vap_inputs(const struct api_args *a, wifi_vap_info_t *v)
{
    wifi_front_haul_bss_t *b = &v->u.bss_info;
    long rate, methods, value;
    const char *text;
#define EXTRA_SCALAR(member, low, high) do { \
    if (has_key(a, #member)) { \
        if (!number(a, #member, low, high, &value)) return 0; \
        b->member = value; \
    } \
} while (0)
    EXTRA_SCALAR(rapidReconnectEnable, 0, 1);
    EXTRA_SCALAR(rapidReconnThreshold, 0, UINT_MAX);
    EXTRA_SCALAR(vapStatsEnable, 0, 1);
    EXTRA_SCALAR(sec_changed, 0, 1);
    EXTRA_SCALAR(wepKeyLength, 0, 128);
    EXTRA_SCALAR(hostap_mgt_frame_ctrl, 0, 1);
    EXTRA_SCALAR(interop_ctrl, 0, 1);
    EXTRA_SCALAR(interop_tel, 0, 1);
    EXTRA_SCALAR(inum_sta, 0, UINT_MAX);
    if (has_key(a, "amenities_speed_tier")) {
        if (!number(a, "amenities_speed_tier", INT_MIN, INT_MAX, &value)) return 0;
        b->am_config.npc.speed_tier = (int)value;
    }
#if defined(ONEWIFI_HAVE_INTF_OFFLOAD_TYPE) && ONEWIFI_HAVE_INTF_OFFLOAD_TYPE
    EXTRA_SCALAR(intf_offload_type, 0, 3);
#else
    if (has_key(a, "intf_offload_type")) return 0;
#endif
#undef EXTRA_SCALAR
    if (has_key(a, "beaconRate")) {
        if (!number(a, "beaconRate", WIFI_BITRATE_DEFAULT, WIFI_BITRATE_54MBPS, &rate) ||
            (rate & (rate - 1))) return 0;
        b->beaconRate = (wifi_bitrate_t)rate;
    }
#define EXTRA_TEXT(key, member) do { \
    if (has_key(a, key)) { \
        text = arg(a, key); \
        if (!text || strlen(text) >= sizeof(member)) return 0; \
        copy_text((char *)(member), sizeof(member), text); \
    } \
} while (0)
    EXTRA_TEXT("repurposed_vap_name", v->repurposed_vap_name);
    EXTRA_TEXT("repurposed_bridge_name", v->repurposed_bridge_name);
    EXTRA_TEXT("beaconRateCtl", b->beaconRateCtl);
    EXTRA_TEXT("interop_info", b->interop_info);
    EXTRA_TEXT("multi_ap_backhaul_ssid", b->multi_ap_backhaul_ssid);
    EXTRA_TEXT("multi_ap_backhaul_network_key", b->multi_ap_backhaul_network_key);
#undef EXTRA_TEXT
    if (has_key(a, "wps_enable")) {
        if (!number(a, "wps_enable", 0, 1, &value)) return 0;
        b->wps.enable = value;
    }
    if (has_key(a, "wps_methods")) {
        if (!number(a, "wps_methods", 0, 0x3fff, &methods)) return 0;
        b->wps.methods = (wifi_onboarding_methods_t)methods;
    }
    if (has_key(a, "wps_pin")) {
        size_t i, length;
        unsigned checksum = 0;
        text = arg(a, "wps_pin");
        if (!text) return 0;
        length = strlen(text);
        if (length != 0 && length != 4 && length != 8) return 0;
        for (i = 0; i < length; ++i) {
            if (text[i] < '0' || text[i] > '9') return 0;
            checksum += (unsigned)(text[i] - '0') * (i % 2 ? 1 : 3);
        }
        if (length == 8 && checksum % 10) return 0;
        copy_text(b->wps.pin, sizeof(b->wps.pin), text);
    }
    if (has_key(a, "vendor_elements_hex")) {
        int length;
        size_t cursor = 0;
        text = arg(a, "vendor_elements_hex");
        if (!text) return 0;
        memset(b->vendor_elements, 0, sizeof(b->vendor_elements));
        length = *text ? parse_hex_bytes(text, b->vendor_elements,
                                         sizeof(b->vendor_elements)) : 0;
        if (length < 0) return 0;
        /* Each complete vendor IE is ID 221, length >= 3 (OUI), payload. */
        while (cursor < (size_t)length) {
            size_t size;
            if (cursor + 2 > (size_t)length || b->vendor_elements[cursor] != 221)
                return 0;
            size = b->vendor_elements[cursor + 1];
            if (size < 3 || cursor + 2 + size > (size_t)length) return 0;
            cursor += 2 + size;
        }
        b->vendor_elements_len = (USHORT)length;
    }
    if (has_key(a, "vendor_elements_len")) {
        if (!number(a, "vendor_elements_len", 0, sizeof(b->vendor_elements), &value) ||
            value != b->vendor_elements_len) return 0;
    }
    return 1;
}
