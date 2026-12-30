/*
 * Extended OneWiFi dispatcher adapters.
 * Included by onewifihal_apis.c after its shared argument/formatting helpers.
 * No process addresses or callback pointers are accepted over IPC.
 */
#if defined(__GNUC__)
extern INT wifi_hal_mgmt_frame_callbacks_register(wifi_receivedMgmtFrame_callback)
    __attribute__((weak));
extern int nvram_get_default_password(char *, int) __attribute__((weak));
extern int wifi_hal_add_station_bridge(char *, char *) __attribute__((weak));
extern INT wifi_hal_getRadioTransmitPower(INT, ULONG *) __attribute__((weak));
extern INT wifi_hal_get_RegDomain(wifi_radio_index_t, UINT *) __attribute__((weak));
extern INT wifi_wpsEvent_callback_register(wifi_wpsEvent_callback) __attribute__((weak));
#else
#error "Optional OneWiFi symbols require weak-symbol support"
#endif

static INT call_wifi_hal_add_station_bridge(const struct api_args *a,
                                            char *out, size_t cap)
{
    char *interface = arg(a, "interface_name"), *bridge = arg(a, "bridge_name");
    (void)out; (void)cap;
    if (!interface || !bridge) return BAD_ARGS;
    if (!strcmp(interface, "NULL")) interface = NULL;
    if (!strcmp(bridge, "NULL")) bridge = NULL;
    if ((interface && (!*interface || strlen(interface) > 15 ||
         strspn(interface, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-") != strlen(interface))) ||
        (bridge && (!*bridge || strlen(bridge) > 15 ||
         strspn(bridge, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-") != strlen(bridge))))
        return BAD_ARGS;
    if (!wifi_hal_add_station_bridge) return HAL_UNAVAILABLE;
    return wifi_hal_add_station_bridge(interface, bridge);
}

static unsigned long extended_mgmt_events, extended_csi_events, extended_wps_events;

static INT extended_wps_callback(INT ap, wifi_wps_ev_t event)
{
    note(&extended_wps_events, ap, NULL, (int)event);
    return RETURN_OK;
}

static INT call_wifi_wpsEvent_callback_register(const struct api_args *a,
                                                char *out, size_t cap)
{
    if (!wifi_wpsEvent_callback_register) return HAL_UNAVAILABLE;
    REGISTER_INT(wifi_wpsEvent_callback_register, extended_wps_callback);
}

static INT call_wifi_hal_getRadioTransmitPower(const struct api_args *a,
                                               char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_POWER"};
    ULONG value = 0;
    ULONG *output = &value;
    int p = select_null_output(a, nulls, COUNT(nulls));
    INT rc;
    NUM("radio_index", INT_MIN, INT_MAX, radio);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0) output = NULL;
    if (!wifi_hal_getRadioTransmitPower) return HAL_UNAVAILABLE;
    rc = wifi_hal_getRadioTransmitPower((INT)radio, output);
    if (rc == RETURN_OK && output != NULL)
        snprintf(out, cap, "tx_power: %lu\n", (unsigned long)value);
    return rc;
}

static INT call_wifi_hal_get_RegDomain(const struct api_args *a,
                                       char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_REG_DOMAIN"};
    UINT value = 0;
    UINT *output = &value;
    int p = select_null_output(a, nulls, COUNT(nulls));
    INT rc;
    NUM("radio_index", 0, UINT_MAX, radio);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0) output = NULL;
    if (!wifi_hal_get_RegDomain) return HAL_UNAVAILABLE;
    rc = wifi_hal_get_RegDomain((wifi_radio_index_t)radio, output);
    if (rc == RETURN_OK && output != NULL)
        snprintf(out, cap, "reg_domain: %u\n", value);
    return rc;
}

#ifdef WIFI_HAL_VERSION_3_PHASE2
static INT extended_mgmt_callback(INT ap, wifi_frame_t *frame)
{
    (void)frame;
    note(&extended_mgmt_events, ap, NULL, 0);
    return RETURN_OK;
}
#else
static INT extended_mgmt_callback(INT ap, UCHAR *mac, UCHAR *frame, UINT len,
                                 wifi_mgmtFrameType_t type, wifi_direction_t dir,
                                 unsigned int frequency)
{
    (void)frame; (void)len; (void)type; (void)dir; (void)frequency;
    note(&extended_mgmt_events, ap, mac, 0);
    return RETURN_OK;
}
#endif

static INT extended_csi_callback(mac_address_t mac, wifi_csi_data_t *data)
{
    (void)data;
    note(&extended_csi_events, -1, mac, 0);
    return RETURN_OK;
}

static INT call_wifi_hal_mgmt_frame_callbacks_register(const struct api_args *a,
                                                       char *out, size_t cap)
{
    if (!wifi_hal_mgmt_frame_callbacks_register) return HAL_UNAVAILABLE;
    REGISTER_INT(wifi_hal_mgmt_frame_callbacks_register, extended_mgmt_callback);
}

DEFINE_REGISTER_VOID(wifi_csi_callback_register, extended_csi_callback)

/* Mapping-only test input: index:ap|sta:name:bridge,... ; '-' is no bridge.
 * Runtime AP/STA settings remain zero; this is not a full VAP configuration.
 */
static int parse_post_init_vaps(const char *text, wifi_radio_index_t radio,
                                wifi_vap_info_map_t *map)
{
    char buffer[VL_MAX_PAYLOAD], *cursor;
    if (!text || !*text || strlen(text) >= sizeof(buffer)) return 0;
    strcpy(buffer, text);
    cursor = buffer;
    while (cursor) {
        char *next = strchr(cursor, ',');
        char *field[4], *part = cursor;
        unsigned int i, j;
        long index;
        struct api_args args = {0};
        wifi_vap_info_t *vap;
        if (next) *next++ = 0;
        if (map->num_vaps >= MAX_NUM_VAP_PER_RADIO) return 0;
        for (i = 0; i < 4; ++i) {
            char *separator = strchr(part, ':');
            field[i] = part;
            if (!*part || (i < 3 && !separator) || (i == 3 && separator))
                return 0;
            if (separator) {
                *separator = 0;
                if (!*part) return 0;
                part = separator + 1;
            }
        }
        args.key[0] = "index";
        args.value[0] = field[0];
        args.count = 1;
        if (!number(&args, "index", 0, UINT_MAX, &index)) return 0;
        for (j = 0; j < map->num_vaps; ++j)
            if (map->vap_array[j].vap_index == (wifi_vap_index_t)index) return 0;
        vap = &map->vap_array[map->num_vaps];
        if (strlen(field[2]) >= sizeof(vap->vap_name) ||
            strlen(field[3]) >= sizeof(vap->bridge_name)) return 0;
        if (!strcmp(field[1], "ap")) vap->vap_mode = wifi_vap_mode_ap;
        else if (!strcmp(field[1], "sta")) vap->vap_mode = wifi_vap_mode_sta;
        else return 0;
        vap->vap_index = (wifi_vap_index_t)index;
        vap->radio_index = radio;
        copy_text(vap->vap_name, sizeof(vap->vap_name), field[2]);
        if (strcmp(field[3], "-"))
            copy_text(vap->bridge_name, sizeof(vap->bridge_name), field[3]);
        ++map->num_vaps;
        cursor = next;
    }
    return map->num_vaps != 0;
}

static INT call_wifi_hal_post_init(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_MAP"};
    static wifi_vap_info_map_t map;
    int p = select_null_output(a, nulls, COUNT(nulls));
    const char *supplied = arg(a, "vap-map");
    INT rc;
    NUM("radio_index", 0, UINT_MAX, radio);
    (void)out; (void)cap;
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0 && supplied && strcmp(supplied, "NULL")) return BAD_ARGS;
    if (p == 0 || (supplied && !strcmp(supplied, "NULL")))
        return wifi_hal_post_init(NULL);
    memset(&map, 0, sizeof(map));
    if (supplied) {
        if (!parse_post_init_vaps(supplied, (wifi_radio_index_t)radio, &map))
            return BAD_ARGS;
    } else if (p != 0) {
        rc = wifi_hal_getRadioVapInfoMap((wifi_radio_index_t)radio, &map);
        if (rc != RETURN_OK) return rc;
        if (!valid_provider_vap_map(&map, (unsigned)radio)) {
            snprintf(out, cap, "error: incomplete provider VAP map; no post_init call made\n");
            return RETURN_ERR;
        }
    }
    return wifi_hal_post_init(p == 0 ? NULL : &map);
}

/* Like the platform getters, select a typed output pointer, call the HAL even
 * for NULL probes, and serialize only successful non-NULL outputs.
 * Never replace a provider's return code with a dispatcher-generated status. */
#define EXT_SCALAR(api, type, key, null_name, field, format, cast_type)       \
static INT call_##api(const struct api_args *a, char *out, size_t cap)        \
{                                                                          \
    static const char *const nulls[] = {null_name};                          \
    type value = 0;                                                        \
    type *output = &value;                                                 \
    int p = select_null_output(a, nulls, COUNT(nulls));                      \
    INT rc;                                                                \
    NUM(key, INT_MIN, INT_MAX, index);                                      \
    if (p == BAD_ARGS) return BAD_ARGS;                                     \
    if (p == 0) output = NULL;                                              \
    rc = api((INT)index, output);                                           \
    if (rc == RETURN_OK && output != NULL)                                  \
        snprintf(out, cap, field ": " format "\n", (cast_type)value);       \
    return rc;                                                             \
}

EXT_SCALAR(wifi_getApManagementFramePowerControl, INT, "ap_index",
           "NULL_DBM", "dbm", "%d", int)
EXT_SCALAR(wifi_getApAclDeviceNum, UINT, "ap_index",
           "NULL_COUNT", "count", "%u", unsigned)

static INT call_wifi_setApManagementFramePowerControl(const struct api_args *a,
                                                       char *out, size_t cap)
{
    NUM("ap_index", INT_MIN, INT_MAX, ap);
    NUM("dbm", INT_MIN, INT_MAX, dbm);
    (void)out; (void)cap;
    return wifi_setApManagementFramePowerControl((INT)ap, (INT)dbm);
}

static INT call_wifi_hal_startScan(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_CHANNELS"};
    int p = select_null_output(a, nulls, COUNT(nulls));
    UINT channels[SCAN_CHANNEL_CAPACITY];
    int count = 0;
    RADIO_INDEX(radio);
    NUM("scan_mode", WIFI_RADIO_SCAN_MODE_NONE, WIFI_RADIO_SCAN_MODE_SELECT_CHANNELS, mode);
    NUM("dwell_time", 0, INT_MAX, dwell);
    (void)out; (void)cap;
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0 || (arg(a, "chan_list") && !strcmp(arg(a, "chan_list"), "NULL"))) {
        long n = 0;
        OPT_NUM("num", 0, UINT_MAX, n);
        return wifi_hal_startScan((wifi_radio_index_t)radio,
                                  (wifi_neighborScanMode_t)mode, (INT)dwell,
                                  (UINT)n, NULL);
    }
    count = parse_scan_channels(arg(a, "chan_list"), channels, COUNT(channels));
    if (count < 0 || !explicit_size_matches(a, "num", count)) return BAD_ARGS;
    return wifi_hal_startScan((wifi_radio_index_t)radio,
                              (wifi_neighborScanMode_t)mode, (INT)dwell,
                              (UINT)count, count ? channels : NULL);
}

static INT call_wifi_getRadioChannelStats(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_STATS"};
    int p = select_null_output(a, nulls, COUNT(nulls));
    UINT channels[SCAN_CHANNEL_CAPACITY];
    wifi_channelStats_t stats[SCAN_CHANNEL_CAPACITY];
    wifi_channelStats_t *output = stats;
    size_t used = 0;
    int n, i;
    INT rc;
    NUM("radio_index", INT_MIN, INT_MAX, radio);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0) output = NULL;
    n = parse_uint_list(arg(a, "chan_list"), channels, COUNT(channels));
    if (n <= 0) return BAD_ARGS;
    memset(stats, 0, sizeof(stats));
    for (i = 0; i < n; ++i) {
        if (channels[i] > INT_MAX) return BAD_ARGS;
        stats[i].ch_number = (INT)channels[i];
        stats[i].ch_in_pool = 1;
    }
    rc = wifi_getRadioChannelStats((INT)radio, output, n);
    if (rc != RETURN_OK || output == NULL) return rc;
    if (!append_text(out, cap, &used, "count: %d\n", n)) return RETURN_ERR;
    for (i = 0; i < n; ++i)
        if (!append_text(out, cap, &used,
                         "channel[%d]: number=%d noise=%d utilization=%d total=%llu busy=%llu\n",
                         i, stats[i].ch_number, stats[i].ch_noise, stats[i].ch_utilization,
                         (unsigned long long)stats[i].ch_utilization_total,
                         (unsigned long long)stats[i].ch_utilization_busy))
            return RETURN_ERR;
    return RETURN_OK;
}

static INT call_wifi_getRadioTrafficStats2(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_STATS"};
    wifi_radioTrafficStats2_t s;
    wifi_radioTrafficStats2_t *output = &s;
    int p = select_null_output(a, nulls, COUNT(nulls));
    size_t used = 0;
    INT rc;
    NUM("radio_index", INT_MIN, INT_MAX, radio);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0) output = NULL;
    memset(&s, 0, sizeof(s));
    rc = wifi_getRadioTrafficStats2((INT)radio, output);
    if (rc != RETURN_OK || output == NULL) return rc;
    STAT_UL(BytesSent);
    STAT_UL(BytesReceived);
    STAT_UL(PacketsSent);
    STAT_UL(PacketsReceived);
    return RETURN_OK;
}

/* These HALs allocate their output arrays; the caller releases them with free,
 * as required by the vendor header ownership contract. */
static INT call_wifi_hal_getNeighboringWiFiStatus(const struct api_args *a,
                                                  char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_ARRAY", "NULL_COUNT"};
    wifi_neighbor_ap2_t *items = NULL;
    UINT count = 0, i;
    wifi_neighbor_ap2_t **items_output = &items;
    UINT *count_output = &count;
    int p = select_null_output(a, nulls, COUNT(nulls));
    size_t used = 0;
    INT rc;
    NUM("radio_index", INT_MIN, INT_MAX, radio);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0) items_output = NULL;
    if (p == 1) count_output = NULL;
    rc = wifi_hal_getNeighboringWiFiStatus((INT)radio, items_output, count_output);
    if (rc == RETURN_OK && items_output != NULL && count_output != NULL) {
        if ((count && !items) ||
            !append_text(out, cap, &used, "count: %u\n", count)) rc = RETURN_ERR;
        for (i = 0; rc == RETURN_OK && items && i < count; ++i)
            if (!append_text(out, cap, &used,
                             "neighbor[%u]: ssid=%.*s bssid=%.*s channel=%u rssi=%d\n",
                             i, (int)sizeof(items[i].ap_SSID), items[i].ap_SSID,
                             (int)sizeof(items[i].ap_BSSID), items[i].ap_BSSID,
                             items[i].ap_Channel, items[i].ap_SignalStrength))
                rc = RETURN_ERR;
    }
    free(items);
    return rc;
}

static INT call_wifi_getApAssociatedDeviceDiagnosticResult3(const struct api_args *a,
                                                            char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_ARRAY", "NULL_COUNT"};
    wifi_associated_dev3_t *items = NULL;
    UINT count = 0, i;
    wifi_associated_dev3_t **items_output = &items;
    UINT *count_output = &count;
    int p = select_null_output(a, nulls, COUNT(nulls));
    size_t used = 0;
    INT rc;
    NUM("ap_index", INT_MIN, INT_MAX, ap);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0) items_output = NULL;
    if (p == 1) count_output = NULL;
    rc = wifi_getApAssociatedDeviceDiagnosticResult3((INT)ap,
                                                     items_output, count_output);
    if (rc == RETURN_OK && items_output != NULL && count_output != NULL) {
        if ((count && !items) ||
            !append_text(out, cap, &used, "count: %u\n", count)) rc = RETURN_ERR;
        for (i = 0; rc == RETURN_OK && items && i < count; ++i) {
            char mac[18];
            format_mac(items[i].cli_MACAddress, mac);
            if (!append_text(out, cap, &used,
                             "client[%u]: mac=%s rssi=%d active=%d\n",
                             i, mac, items[i].cli_SignalStrength, (int)items[i].cli_Active))
                rc = RETURN_ERR;
        }
    }
    free(items);
    return rc;
}

/* Defaults/NVRAM APIs have no buffer-length parameter. Use storage larger than
 * the HAL SSID/passphrase/radius/PIN field limits and always bound formatting. */
#define EXT_TEXT(api, indexed)                                              \
static INT call_##api(const struct api_args *a, char *out, size_t cap)        \
{                                                                          \
    static const char *const nulls[] = {"NULL_BUFFER"};                      \
    char value[1024] = {0};                                                \
    char *output = value;                                                  \
    int p = select_null_output(a, nulls, COUNT(nulls));                      \
    INT rc;                                                                \
    if (p == BAD_ARGS) return BAD_ARGS;                                     \
    if (p == 0) output = NULL;                                              \
    indexed                                                                \
    value[sizeof(value) - 1] = 0;                                           \
    if (rc == RETURN_OK && output != NULL)                                  \
        snprintf(out, cap, "value: %s\n", value);                           \
    return rc;                                                             \
}
#define EXT_INDEXED(api) EXT_TEXT(api,                                      \
    NUM("vap_index", INT_MIN, INT_MAX, index);                              \
    rc = api(output, (int)index);)
#define EXT_DEFAULT(api) EXT_TEXT(api, rc = api(output);)

/* Country codes use the documented test contract: eight zeroed bytes.
 * Never hide a provider's missing terminator by overwriting its last byte. */
static INT call_wifi_hal_get_default_country_code(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_BUFFER"};
    char value[8] = {0};
    char *output = value;
    int p = select_null_output(a, nulls, COUNT(nulls));
    INT rc;
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0) output = NULL;
    rc = wifi_hal_get_default_country_code(output);
    if (rc == RETURN_OK && output != NULL) {
        if (!memchr(value, 0, sizeof(value))) return RETURN_ERR;
        snprintf(out, cap, "value: %s\n", value);
    }
    return rc;
}
static INT call_wifi_hal_get_default_wps_pin(const struct api_args *a,
                                            char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_BUFFER"};
    char value[16] = {0};
    char *output = value;
    int p = select_null_output(a, nulls, COUNT(nulls));
    INT rc;
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0) output = NULL;
    rc = wifi_hal_get_default_wps_pin(output);
    if (rc == RETURN_OK && output != NULL) {
        if (!memchr(value, 0, sizeof(value))) return RETURN_ERR;
        snprintf(out, cap, "value: %s\n", value);
    }
    return rc;
}
static INT call_wifi_hal_get_default_keypassphrase(const struct api_args *a,
                                                   char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_BUFFER"};
    char value[64] = {0};
    char *output = value;
    int p = select_null_output(a, nulls, COUNT(nulls));
    INT rc;
    NUM("vap_index", INT_MIN, INT_MAX, index);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0) output = NULL;
    rc = wifi_hal_get_default_keypassphrase(output, (int)index);
    if (rc == RETURN_OK && output != NULL) {
        if (!memchr(value, 0, sizeof(value))) return RETURN_ERR;
        snprintf(out, cap, "value: %s\n", value);
    }
    return rc;
}
static INT call_wifi_hal_get_default_ssid(const struct api_args *a,
                                         char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_BUFFER"};
    char value[64] = {0};
    char *output = value;
    int p = select_null_output(a, nulls, COUNT(nulls));
    INT rc;
    NUM("vap_index", INT_MIN, INT_MAX, index);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0) output = NULL;
    rc = wifi_hal_get_default_ssid(output, (int)index);
    if (rc == RETURN_OK && output != NULL) {
        if (!memchr(value, 0, sizeof(value))) return RETURN_ERR;
        snprintf(out, cap, "value: %s\n", value);
    }
    return rc;
}
EXT_INDEXED(wifi_hal_get_default_radius_key)
static INT call_nvram_get_current_password(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_BUFFER"};
    char value[64] = {0};
    char *output = value;
    int p = select_null_output(a, nulls, COUNT(nulls));
    INT rc;
    NUM("vap_index", INT_MIN, INT_MAX, index);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0) output = NULL;
    rc = nvram_get_current_password(output, (int)index);
    if (rc == RETURN_OK && output != NULL) {
        if (!memchr(value, 0, sizeof(value))) return RETURN_ERR;
        snprintf(out, cap, "value: %s\n", value);
    }
    return rc;
}
static INT call_nvram_get_current_ssid(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_BUFFER"};
    char value[64] = {0};
    char *output = value;
    int p = select_null_output(a, nulls, COUNT(nulls));
    INT rc;
    NUM("vap_index", INT_MIN, INT_MAX, index);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0) output = NULL;
    rc = nvram_get_current_ssid(output, (int)index);
    if (rc == RETURN_OK && output != NULL) {
        if (!memchr(value, 0, sizeof(value))) return RETURN_ERR;
        snprintf(out, cap, "value: %s\n", value);
    }
    return rc;
}

static INT call_nvram_get_default_password(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_BUFFER"};
    char value[64] = {0};
    char *output = value;
    int p = select_null_output(a, nulls, COUNT(nulls));
    INT rc;
    NUM("vap_index", INT_MIN, INT_MAX, index);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0) output = NULL;
    if (!nvram_get_default_password) return HAL_UNAVAILABLE;
    rc = nvram_get_default_password(output, (int)index);
    if (rc == RETURN_OK && output != NULL && !memchr(value, '\0', sizeof(value)))
        return BAD_ARGS;
    if (rc == RETURN_OK && output != NULL) snprintf(out, cap, "value: %s\n", value);
    return rc;
}

#define EXT_NVRAM_SCALAR(api, type, key, field)                              \
static INT call_##api(const struct api_args *a, char *out, size_t cap)        \
{                                                                          \
    static const char *const nulls[] = {"NULL_VALUE"};                       \
    type value = 0;                                                        \
    type *output = &value;                                                 \
    int p = select_null_output(a, nulls, COUNT(nulls));                      \
    INT rc;                                                                \
    NUM(key, INT_MIN, INT_MAX, index);                                      \
    if (p == BAD_ARGS) return BAD_ARGS;                                     \
    if (p == 0) output = NULL;                                              \
    rc = api(output, (int)index);                                           \
    if (rc == RETURN_OK && output != NULL)                                  \
        snprintf(out, cap, field ": %d\n", (int)value);                     \
    return rc;                                                             \
}
static INT call_nvram_get_mgmt_frame_power_control(const struct api_args *a,
                                                   char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_VALUE"};
    int value = 0;
    int *output = &value;
    int p = select_null_output(a, nulls, COUNT(nulls));
    INT rc;
    NUM("vap_index", INT_MIN, INT_MAX, index);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0) output = NULL;
    rc = nvram_get_mgmt_frame_power_control((int)index, output);
    if (rc == RETURN_OK && output != NULL) snprintf(out, cap, "dbm: %d\n", value);
    return rc;
}

EXT_NVRAM_SCALAR(nvram_get_vap_enable_status, BOOL, "vap_index", "enabled")

static INT call_nvram_get_radio_enable_status(const struct api_args *a,
                                               char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_VALUE"};
    BOOL value = 0;
    BOOL *output = &value;
    int p = select_null_output(a, nulls, COUNT(nulls));
    INT rc;
    NUM("radio_index", INT_MIN, INT_MAX, index);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0) output = NULL;
    rc = nvram_get_radio_enable_status(output, (int)index);
    if (rc == RETURN_OK && output != NULL) snprintf(out, cap, "enabled: %d\n", (int)value);
    return rc;
}

static INT call_is_db_upgrade_required(const struct api_args *a, char *out, size_t cap)
{
    char *firmware = arg(a, "inactive_firmware");
    if (!firmware || !*firmware || strlen(firmware) > 255) return BAD_ARGS;
    snprintf(out, cap, "required: %d\n",
             (int)is_db_upgrade_required(strcmp(firmware, "NULL") == 0 ? NULL : firmware));
    return RETURN_OK;
}

static INT call_enablePassPointSettings(const struct api_args *a, char *out, size_t cap)
{
    NUM("ap_index", INT_MIN, INT_MAX, ap);
    NUM("passpoint_enable", 0, 1, enabled);
    NUM("downstream_disable", 0, 1, downstream);
    NUM("p2p_disable", 0, 1, p2p);
    NUM("layer2_tif", 0, 1, layer2);
    (void)out; (void)cap;
    return enablePassPointSettings((int)ap, (BOOL)enabled, (BOOL)downstream,
                                    (BOOL)p2p, (BOOL)layer2);
}

static INT call_wifi_hal_set_neighbor_report(const struct api_args *a, char *out, size_t cap)
{
    mac_address_t mac;
    int null_mac = arg(a, "mac") && !strcmp(arg(a, "mac"), "NULL");
    NUM("ap_index", 0, UINT_MAX, ap);
    NUM("add", 0, 1, add);
    if (!null_mac && !parse_mac(arg(a, "mac"), mac)) return BAD_ARGS;
    (void)out; (void)cap;
    wifi_hal_set_neighbor_report((uint)ap, (uint)add, null_mac ? NULL : mac);
    return RETURN_OK;
}

static INT call_wifi_hal_configNeighborReports(const struct api_args *a, char *out, size_t cap)
{
    NUM("ap_index", 0, UINT_MAX, ap);
    NUM("enable", 0, 1, enabled);
    NUM("auto_resp", 0, 1, auto_resp);
    (void)out; (void)cap;
    return wifi_hal_configNeighborReports((UINT)ap, enabled != 0, auto_resp != 0);
}

#include "onewifi_neighbor_structure.inc"

/* One report per request, or count=0 to clear. Comma-separated BSSIDs/channels
 * are accepted for a bounded array of reports with common info/op_class/phy. */
static INT call_wifi_hal_setNeighborReports(const struct api_args *a, char *out, size_t cap)
{
    wifi_NeighborReport_t reports[16];
    UINT channels[16];
    char macs[16 * 18], *save = NULL, *token;
    long info = 0, op_class = 0, phy = 0;
    int n, i = 0;
    /* Header variants advertise different VAP capacities. The provider owns
     * actual AP-index validity; retain signed-negative parsing rejection. */
    NUM("ap_index", 0, INT_MAX, ap);
    NUM("count", 0, 16, count);
    (void)out; (void)cap;
    if (has_key(a, "report_field") != has_key(a, "report_value")) return BAD_ARGS;
    if (has_key(a, "report_field") &&
        (count != 1 || !arg(a, "macs") || !strcmp(arg(a, "macs"), "NULL")))
        return BAD_ARGS;
    OPT_NUM("info", 0, UINT_MAX, info);
    OPT_NUM("op_class", 0, 255, op_class);
    OPT_NUM("phy", 0, 255, phy);
    memset(reports, 0, sizeof(reports));
    if (!count) {
        if (arg(a, "macs") || arg(a, "channels")) return BAD_ARGS;
        return wifi_hal_setNeighborReports((UINT)ap, 0, NULL);
    }
    if (arg(a, "macs") && !strcmp(arg(a, "macs"), "NULL"))
        return wifi_hal_setNeighborReports((UINT)ap, (UINT)count, NULL);
    if (!arg(a, "macs") || strlen(arg(a, "macs")) >= sizeof(macs)) return BAD_ARGS;
    n = parse_uint_list(arg(a, "channels"), channels, COUNT(channels));
    if (n != count) return BAD_ARGS;
    copy_text(macs, sizeof(macs), arg(a, "macs"));
    /* strtok would hide empty entries, so validate the exact textual length. */
    if (strlen(macs) != (size_t)count * 18 - 1) return BAD_ARGS;
    token = strtok_r(macs, ",", &save);
    while (token && i < count) {
        if (!channels[i] || channels[i] > 255 ||
            !parse_mac(token, reports[i].bssid)) return BAD_ARGS;
        reports[i].channel = (UCHAR)channels[i];
        reports[i].info = (UINT)info;
        reports[i].opClass = (UCHAR)op_class;
        reports[i].phyTable = (UCHAR)phy;
        ++i;
        token = strtok_r(NULL, ",", &save);
    }
    if (i != count || token) return BAD_ARGS;
    if (has_key(a, "report_field") &&
        !neighbor_field(&reports[0], arg(a, "report_field"), arg(a, "report_value")))
        return BAD_ARGS;
    return wifi_hal_setNeighborReports((UINT)ap, (UINT)count, reports);
}

#include "onewifi_acs_structure.inc"

static INT call_wifi_hal_set_acs_keep_out_chans(const struct api_args *a,
                                               char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL"};
    static wifi_radio_operationParam_t param; /* large vendor structure */
    INT rc;
    const char *updates = arg(a, "operation_updates");
    int p = select_null_output(a, nulls, COUNT(nulls));
    NUM("radio_index", INT_MIN, INT_MAX, radio);
    NUM("band", 0, INT_MAX, band);
    NUM("channel", 0, UINT_MAX, channel);
    NUM("channel_width", 0, INT_MAX, width);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (has_key(a, "operation_updates") && !updates) return BAD_ARGS;
    /* NULL and negative-index cases intentionally reach the native ACS API.
     * No unsigned getter call is made for a negative radio index. */
    if (p == 0) {
        if (updates) return BAD_ARGS;
        return wifi_hal_set_acs_keep_out_chans(NULL, (int)radio);
    }
    memset(&param, 0, sizeof(param));
    if (radio >= 0) {
        if (!wifi_getRadioOperatingParameters) return HAL_UNAVAILABLE;
        rc = wifi_getRadioOperatingParameters((wifi_radio_index_t)radio, &param);
        if (rc != RETURN_OK) {
            snprintf(out, cap,
                     "error: ACS baseline read failed (radio=%ld, status=%d); no ACS call made\n",
                     radio, (int)rc);
            return rc;
        }
    } else if (updates) return BAD_ARGS;
    param.band = (wifi_freq_bands_t)band;
    param.channel = (UINT)channel;
    param.channelWidth = (wifi_channelBandwidth_t)width;
    /* Updates may replace the three legacy fields too; last explicit layer wins. */
    if (!acs_apply_updates(&param, updates)) return BAD_ARGS;
    return wifi_hal_set_acs_keep_out_chans(&param, (int)radio);
}

static INT call_wifi_sendActionFrameExt(const struct api_args *a, char *out, size_t cap)
{
    mac_address_t mac;
    UCHAR frame[DATA_FRAME_CAPACITY];
    const char *mac_arg = arg(a, "mac");
    const char *frame_arg = arg(a, "frame");
    int null_mac = mac_arg && !strcmp(mac_arg, "NULL");
    int null_frame = frame_arg && !strcmp(frame_arg, "NULL");
    int len;
    AP_INDEX(ap);
    NUM("frequency", 1, UINT_MAX, frequency);
    NUM("wait", 0, UINT_MAX, wait);
    (void)out; (void)cap;
    if (!null_mac && !parse_mac(mac_arg, mac)) return BAD_ARGS;
    if (null_frame) {
        NUM("len", 1, DATA_FRAME_CAPACITY, null_len);
        len = (int)null_len;
    } else {
        len = parse_hex_bytes(frame_arg, frame, sizeof(frame));
        if (len <= 0 || !explicit_size_matches(a, "len", len)) return BAD_ARGS;
    }
    return wifi_sendActionFrameExt((INT)ap, null_mac ? NULL : mac,
                                   (UINT)frequency, (UINT)wait,
                                   null_frame ? NULL : frame, (UINT)len);
}

static INT call_wifi_hal_send_mgmt_frame_response(const struct api_args *a,
                                                  char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_FRAME", "NULL_MAC"};
    int p = select_null_output(a, nulls, COUNT(nulls));
    mac_address_t mac;
    uint8_t frame[DATA_FRAME_CAPACITY];
    int null_mac = arg(a, "mac") && !strcmp(arg(a, "mac"), "NULL");
    int null_frame = arg(a, "frame") && !strcmp(arg(a, "frame"), "NULL");
    int len;
    AP_INDEX(ap);
    NUM("type", INT_MIN, INT_MAX, type);
    NUM("status", INT_MIN, INT_MAX, status);
    NUM("status_code", INT_MIN, INT_MAX, code);
    NUM("rssi", INT_MIN, INT_MAX, rssi);
    (void)out; (void)cap;
    if (p == BAD_ARGS) return BAD_ARGS;
    if (!null_mac && p != 1 && !parse_mac(arg(a, "mac"), mac)) return BAD_ARGS;
    if (null_frame) {
        NUM("len", 1, DATA_FRAME_CAPACITY, null_len);
        len = (int)null_len;
    } else {
        len = parse_hex_bytes(arg(a, "frame"), frame, sizeof(frame));
        if (len <= 0 || !explicit_size_matches(a, "len", len)) return BAD_ARGS;
    }
    return wifi_hal_send_mgmt_frame_response((int)ap, (int)type, (int)status,
                                              (int)code, null_frame || p == 0 ? NULL : frame,
                                              null_mac || p == 1 ? NULL : mac, len, (int)rssi);
}

static INT call_wifi_setGASConfiguration(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_CONFIG"};
    int p = select_null_output(a, nulls, COUNT(nulls));
    wifi_GASConfiguration_t config;
    NUM("advertisement_id", 0, UINT_MAX, id);
    NUM("pause", 0, 1, pause);
    NUM("response_timeout", 0, UINT_MAX, timeout);
    NUM("comeback_delay", 0, UINT_MAX, delay);
    NUM("buffering_time", 0, UINT_MAX, buffering);
    NUM("response_limit", 0, UINT_MAX, limit);
    (void)out; (void)cap;
    if (p == BAD_ARGS) return BAD_ARGS;
    memset(&config, 0, sizeof(config));
    config.AdvertisementID = (UINT)id;
    config.PauseForServerResponse = (BOOL)pause;
    config.ResponseTimeout = (UINT)timeout;
    config.ComeBackDelay = (UINT)delay;
    config.ResponseBufferingTime = (UINT)buffering;
    config.QueryResponseLengthLimit = (UINT)limit;
    return wifi_setGASConfiguration((UINT)id, p == 0 ? NULL : &config);
}

/* A single ANQP/HS element is built locally; no linked-list addresses cross IPC. */
static INT call_wifi_anqpSendResponse(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_HEAD", "NULL_MAC", "NULL_VALUE", "NULL_DATA"};
    int p = select_null_output(a, nulls, COUNT(nulls));
    mac_address_t mac;
    UCHAR data[DATA_FRAME_CAPACITY];
    wifi_anqp_elem_t element;
    wifi_anqp_node_t node;
    int len;
    AP_INDEX(ap);
    NUM("token", 0, 255, token);
    NUM("id_type", 0, 1, type);
    NUM("element_id", 0, 65535, id);
    (void)out; (void)cap;
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p != 1 && !parse_mac(arg(a, "mac"), mac)) return BAD_ARGS;
    len = parse_hex_bytes(arg(a, "data"), data, sizeof(data));
    if (len <= 0 || (type == 1 && id > 255)) return BAD_ARGS;
    if (type == wifi_anqp_id_type_hs) {
        if (id <= wifi_anqp_element_hs_subtype_reserved_0 ||
            id >= wifi_anqp_element_hs_subtype_reserved_2 ||
            id == wifi_anqp_element_hs_subtype_reserved_1) return BAD_ARGS;
    } else if (!((id >= wifi_anqp_element_name_query_list &&
                  id <= wifi_anqp_element_name_network_auth_type_with_timestamp) ||
                 id == wifi_anqp_element_name_vendor_specific)) {
        return BAD_ARGS;
    }
    memset(&element, 0, sizeof(element));
    element.type = (wifi_anqp_id_type_t)type;
    if (type) element.u.anqp_hs_id = (wifi_anqp_element_hs_subtype_t)id;
    else element.u.anqp_elem_id = (wifi_anqp_element_name_t)id;
    element.len = (UINT)len;
    element.data = p == 3 ? NULL : data;
    node.next = NULL;
    node.value = p == 2 ? NULL : &element;
    return wifi_anqpSendResponse((UINT)ap, p == 1 ? NULL : mac,
                                 (unsigned char)token, p == 0 ? NULL : &node);
}
