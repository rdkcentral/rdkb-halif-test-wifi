/* Explicit connect matrix inputs. Legacy connect construction is unchanged. */
static int connect_bss_override(const struct api_args *a, wifi_bss_info_t *bss)
{
    const char *member = arg(a, "bss_field"), *value = arg(a, "bss_value");
    const char *digit;
    char *end;
    long long n;
    int length;
    if (!has_key(a, "bss_field") && !has_key(a, "bss_value")) return 1;
    if (!member || !value || !*value ||
        has_key(a, "bssid") || has_key(a, "ssid") || has_key(a, "freq") ||
        has_key(a, "output-pointer")) return 0;
    memset(bss, 0, sizeof(*bss));
    if (!parse_mac("AA:BB:CC:DD:EE:FF", bss->bssid)) return 0;
    copy_text(bss->ssid, sizeof(bss->ssid), "TestWiFi");
    bss->rssi = -55;
    bss->caps = 1073;
    bss->beacon_int = 100;
    bss->freq = 5180;
    memset(bss->ie, 0xaa, sizeof(bss->ie));
    bss->ie_len = 128;
    bss->sec_mode = (wifi_security_modes_t)16;
    bss->enc_method = (wifi_encryption_method_t)2;
    bss->oper_freq_band = (wifi_freq_bands_t)2;
    bss->supp_standards = (wifi_ieee80211Variant_t)128;
    bss->oper_standards = (wifi_ieee80211Variant_t)128;
    bss->supp_chan_bw = (wifi_channelBandwidth_t)4;
    bss->oper_chan_bw = (wifi_channelBandwidth_t)4;
    bss->basic_rates = (wifi_bitrate_t)512;
    bss->supp_rates = (wifi_bitrate_t)4096;
    bss->dtim_period = 3;
    bss->chan_utilization = 50;
    bss->noise = -95;
    bss->snr = 40;
    bss->bss_load_element_present = 1;
    bss->station_cnt = 20;
    if (!strcmp(member, "bssid")) return parse_mac(value, bss->bssid);
    if (!strcmp(member, "ssid")) {
        memset(bss->ssid, 0, sizeof(bss->ssid));
        if (!strcmp(value, "-")) bss->ssid[0] = 0;
        else {
            if (strlen(value) > 31 || strlen(value) >= sizeof(bss->ssid)) return 0;
            copy_text(bss->ssid, sizeof(bss->ssid), value);
        }
        return 1;
    }
    if (!strcmp(member, "ie")) {
        memset(bss->ie, 0, sizeof(bss->ie));
        length = parse_hex_bytes(value, bss->ie, sizeof(bss->ie));
        if (length < 0) return 0;
        bss->ie_len = (size_t)length;
        return 1;
    }
    digit = value;
    if (*digit == '-') ++digit;
    if (!*digit) return 0;
    for (; *digit; ++digit) if (*digit < '0' || *digit > '9') return 0;
    errno = 0;
    n = strtoll(value, &end, 10);
    if (errno || *end) return 0;
#define BSS_NUMBER(field, type, low, high) \
    if (!strcmp(member, #field)) { \
        if (n < (long long)(low) || n > (long long)(high)) return 0; \
        bss->field = (type)n; return 1; \
    }
    BSS_NUMBER(rssi, int, -128, 0)
    BSS_NUMBER(caps, unsigned short, 0, 65535)
    BSS_NUMBER(beacon_int, unsigned int, 1, 65535)
    BSS_NUMBER(freq, unsigned int, 2412, 7125)
    BSS_NUMBER(ie_len, size_t, 0, sizeof(bss->ie))
    BSS_NUMBER(sec_mode, wifi_security_modes_t, 1, 8192)
    BSS_NUMBER(enc_method, wifi_encryption_method_t, 0, 6)
    BSS_NUMBER(oper_freq_band, wifi_freq_bands_t, 1, 32)
    BSS_NUMBER(supp_standards, wifi_ieee80211Variant_t, 1, 512)
    BSS_NUMBER(oper_standards, wifi_ieee80211Variant_t, 1, 512)
    BSS_NUMBER(supp_chan_bw, wifi_channelBandwidth_t, 1, 32)
    BSS_NUMBER(oper_chan_bw, wifi_channelBandwidth_t, 1, 32)
    BSS_NUMBER(basic_rates, wifi_bitrate_t, 1, 4096)
    BSS_NUMBER(supp_rates, wifi_bitrate_t, 1, 4096)
    BSS_NUMBER(dtim_period, unsigned int, 1, 255)
    BSS_NUMBER(chan_utilization, unsigned int, 0, 255)
    BSS_NUMBER(noise, int, -127, 0)
    BSS_NUMBER(snr, int, 0, 127)
    BSS_NUMBER(bss_load_element_present, BOOL, 0, 1)
    BSS_NUMBER(station_cnt, unsigned int, 0, 4294967295ULL)
#undef BSS_NUMBER
    return 0;
}
