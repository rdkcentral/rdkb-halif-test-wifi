/*
 * If not stated otherwise in this file or this component's LICENSE file the
 * following copyright and licenses apply:
 *
 * Copyright 2026 RDK Management
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 * http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
*/


/*
 * OneWiFi BSP dispatcher: exposes the framework contract from
 * wifi_hal_rdk_framework.h and the explicitly registered vendor wifi_* APIs.
 * Calls resolve through the configured adapter/framework and vendor HAL
 * libraries; no HAL implementation or mock lives here.
 */
/* _DEFAULT_SOURCE keeps POSIX.1-2008 and the BSD typedefs (uint) that
 * the adapter header wifi_hal_rdk_framework.h relies on. */
#define _GNU_SOURCE
#define _DEFAULT_SOURCE
#include "onewifihal_apis.h"
#include <dlfcn.h>
#include <errno.h>
#include <limits.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* Included after the system headers: it defines short names such as INT,
 * UINT, CHAR and BOOL as typedefs/macros.
 */
#include "wifi_hal.h"
#include "wifi_hal_rdk_framework.h"
#include "onewifi_bsp_compat.h"

/* Typed HAL objects stay here; only text crosses IPC. */
static int invalid_request(char *response, size_t capacity, const char *message)
{
    snprintf(response, capacity, "status: -1\nerror: %s\n", message);
    return VL_INVALID_REQUEST;
}

/* Command adapters own every output object; only bounded text crosses IPC. */
/* Private adapter statuses, outside the vendor's documented HAL status range. */
#define BAD_ARGS (-32001)
#define HAL_UNAVAILABLE (-32000)
#define OUT_NONE (-1)
#define ARG_COUNT 128
#define COUNT(array) (sizeof(array) / sizeof((array)[0]))
/* A NULL value is a JSON null; adapters map supported pointer inputs to HAL NULL. */
struct api_args { const char *key[ARG_COUNT]; char *value[ARG_COUNT]; size_t count; };

static int has_key(const struct api_args *a, const char *key)
{
    size_t i;
    for (i = 0; i < a->count; ++i)
        if (!strcmp(a->key[i], key)) return 1;
    return 0;
}

static char *arg(const struct api_args *a, const char *key)
{
    size_t i;
    for (i = 0; i < a->count; ++i)
        if (!strcmp(a->key[i], key)) return a->value[i];
    return NULL;
}

static int number(const struct api_args *a, const char *key, long min, long max, long *out)
{
    const char *p = arg(a, key), *digit = p;
    char *end;
    long value;
    if (!p || !*p) return 0;
    if (*digit == '-' && min < 0) ++digit;
    if (!*digit) return 0;
    for (; *digit; ++digit) if (*digit < '0' || *digit > '9') return 0;
    errno = 0;
    value = strtol(p, &end, 10);
    if (errno || *end || value < min || value > max) return 0;
    *out = value;
    return 1;
}
#define NUM(key, min, max, var) long var; if (!number(a, key, min, max, &var)) return BAD_ARGS
#define AP_INDEX(var) NUM("ap_index", 0, MAX_NUM_RADIOS * MAX_NUM_VAP_PER_RADIO - 1, var)
#define RADIO_INDEX(var) NUM("radio_index", 0, MAX_NUM_RADIOS - 1, var)
/* Optional numeric option: keeps the default when the key is absent. */
#define OPT_NUM(key, min, max, var) \
    if (arg(a, key) != NULL && !number(a, key, min, max, &var)) return BAD_ARGS

/* Omitted sizes are derived for compatibility. Explicit sizes must describe
 * the entire supplied buffer; never hand a larger length to the HAL. */
static int explicit_size_matches(const struct api_args *a, const char *key, int actual)
{
    long value;
    return !has_key(a, key) ||
        (number(a, key, 0, actual, &value) && value == actual);
}

/* Incremental formatter rejects overflow rather than returning truncated data. */
static int append_text(char *out, size_t cap, size_t *used, const char *format, ...)
{
    int n;
    va_list ap;
    if (*used >= cap) return 0;
    va_start(ap, format);
    n = vsnprintf(out + *used, cap - *used, format, ap);
    va_end(ap);
    if (n < 0 || (size_t)n >= cap - *used) return 0;
    *used += (size_t)n;
    return 1;
}

/*
 * Optional --output-pointer token selects local pointers, like platform HAL.
 * Supported NULL probes reach the HAL; no address ever crosses IPC.
 *   BUFFER (default) / DEFAULT  every output is a valid object.
 *   NULL                        the API's first listed output is NULL.
 *   NULL_<NAME>                 the named output is NULL (names per adapter).
 * Returns OUT_NONE, the index of the output to pass as NULL, or BAD_ARGS.
 */
static int select_null_output(const struct api_args *a,
                              const char *const *names, size_t count)
{
    const char *mode = arg(a, "output-pointer");
    size_t i;
    if (mode == NULL || !strcmp(mode, "BUFFER") || !strcmp(mode, "DEFAULT"))
        return OUT_NONE;
    if (!strcmp(mode, "NULL"))
        return 0;
    for (i = 0; i < count; ++i)
        if (!strcmp(mode, names[i])) return (int)i;
    return BAD_ARGS;
}

/* ------------------------------------------------------------------ */
/* Text helpers                                                        */
/* ------------------------------------------------------------------ */

static int hex_value(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

/* Parse "aa:bb:cc:dd:ee:ff" into 6 octets; reject anything else. */
static int parse_mac(const char *text, mac_address_t mac)
{
    size_t i;
    if (!text || strlen(text) != 17) return 0;
    for (i = 0; i < 6; ++i) {
        int high = hex_value(text[i * 3]);
        int low = hex_value(text[i * 3 + 1]);
        if (high < 0 || low < 0) return 0;
        if (i < 5 && text[i * 3 + 2] != ':') return 0;
        mac[i] = (unsigned char)((high << 4) | low);
    }
    return 1;
}

static void format_mac(const unsigned char mac[6], char out[18])
{
    snprintf(out, 18, "%02x:%02x:%02x:%02x:%02x:%02x",
             mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
}

/* Parse an even-length hex string into bytes; returns the byte count or -1. */
static int parse_hex_bytes(const char *text, unsigned char *out, size_t cap)
{
    size_t len, i;
    if (!text) return -1;
    len = strlen(text);
    if (len == 0 || (len & 1) || len / 2 > cap) return -1;
    for (i = 0; i < len / 2; ++i) {
        int high = hex_value(text[i * 2]), low = hex_value(text[i * 2 + 1]);
        if (high < 0 || low < 0) return -1;
        out[i] = (unsigned char)((high << 4) | low);
    }
    return (int)(len / 2);
}

/* Copy a bounded text field, always NUL terminating the destination. */
static void copy_text(char *dst, size_t cap, const char *src)
{
    size_t n = strlen(src);
    if (n >= cap) n = cap - 1;
    memcpy(dst, src, n);
    dst[n] = 0;
}

/* Parse "a,b,c" into a UINT list; returns the count or -1. */
static int parse_uint_list(const char *text, UINT *out, size_t cap)
{
    size_t count = 0;
    const char *p = text;
    if (!text || !*text) return -1;
    while (*p) {
        char *end;
        unsigned long v;
        if (*p < '0' || *p > '9' || count == cap) return -1;
        errno = 0;
        v = strtoul(p, &end, 10);
        if (errno || v > UINT_MAX) return -1;
        out[count++] = (UINT)v;
        if (*end == ',') { p = end + 1; if (!*p) return -1; }
        else if (*end) return -1;
        else p = end;
    }
    return (int)count;
}

/* ------------------------------------------------------------------ */
/* Server-local callbacks                                              */
/* ------------------------------------------------------------------ */

/* Callbacks cannot cross IPC, so registration installs these recorders and
 * the harness APIs below report what they saw. State resets with the process.
 */
static struct {
    unsigned long associated, disassociated, deauth, status_code, stamode;
    unsigned long max_client_rejections;
    unsigned long radius_fallback, radius_eap_failure, frame_hooks;
    unsigned long vap_status, anqp, chan_events, scan_results, sta_connection;
    char last_mac[18];
    int last_ap_index;
    int last_reason;
} events;

static void note(unsigned long *counter, int ap_index, const unsigned char *mac, int reason)
{
    ++*counter;
    events.last_ap_index = ap_index;
    events.last_reason = reason;
    if (mac) format_mac(mac, events.last_mac);
}

static void note_text_mac(unsigned long *counter, int ap_index, const char *mac, int reason)
{
    ++*counter;
    events.last_ap_index = ap_index;
    events.last_reason = reason;
    if (mac) copy_text(events.last_mac, sizeof(events.last_mac), mac);
}

#ifdef WIFI_HAL_VERSION_3_PHASE2
static INT on_associated(INT ap_index, wifi_associated_dev3_t *dev)
#else
static INT on_associated(INT ap_index, wifi_associated_dev_t *dev)
#endif
{
    if (dev == NULL) return RETURN_ERR;
    note(&events.associated, ap_index, dev->cli_MACAddress, 0);
    return RETURN_OK;
}

static INT on_disassociated(INT ap_index, char *mac, char *dest_mac, INT frame_type, INT event_type)
{
    (void)dest_mac; (void)frame_type;
    note_text_mac(&events.disassociated, ap_index, mac, event_type);
    return RETURN_OK;
}

static INT on_deauth(int ap_index, char *mac, char *dest_mac, int frame_type, int reason)
{
    (void)dest_mac; (void)frame_type;
    note_text_mac(&events.deauth, ap_index, mac, reason);
    return RETURN_OK;
}

static INT on_status_code(int ap_index, char *src_mac, char *dest_mac, int frame_type, int status)
{
    (void)dest_mac; (void)frame_type;
    note_text_mac(&events.status_code, ap_index, src_mac, status);
    return RETURN_OK;
}

static INT on_stamode(int ap_index, char *mac, int key_mgmt, int type, int radio, int mode)
{
    (void)key_mgmt; (void)type; (void)radio;
    note_text_mac(&events.stamode, ap_index, mac, mode);
    return RETURN_OK;
}

static INT on_max_client_rejection(INT ap_index, char *mac, INT reason)
{
    note_text_mac(&events.max_client_rejections, ap_index, mac, reason);
    return RETURN_OK;
}

static INT on_radius_fallback(INT ap_index, INT failure_reason)
{
    note(&events.radius_fallback, ap_index, NULL, failure_reason);
    return RETURN_OK;
}

static INT on_radius_eap_failure(INT ap_index, mac_address_t sta_mac, INT failure_reason)
{
    note(&events.radius_eap_failure, ap_index, sta_mac, failure_reason);
    return RETURN_OK;
}

static INT on_frame_hook(INT ap_index, wifi_mgmtFrameType_t type)
{
    note(&events.frame_hooks, ap_index, NULL, (int)type);
    return RETURN_OK;
}

static INT on_vap_status(INT ap_index, wifi_vapstatus_t status)
{
    note(&events.vap_status, ap_index, NULL, (int)status);
    return RETURN_OK;
}

static void on_anqp(UINT ap_index, mac_address_t sta, unsigned char token, wifi_anqp_node_t *list)
{
    (void)list;
    note(&events.anqp, (int)ap_index, sta, (int)token);
}

static void on_chan_event(wifi_channel_change_event_t ev)
{
    note(&events.chan_events, (int)ev.radioIndex, NULL, (int)ev.event);
}

static INT on_scan_results(wifi_radio_index_t index, wifi_bss_info_t **bss, UINT *num_bss)
{
    (void)bss;
    note(&events.scan_results, (int)index, NULL, num_bss ? (int)*num_bss : 0);
    return RETURN_OK;
}

static INT on_sta_connection(INT ap_index, wifi_bss_info_t *bss, wifi_station_stats_t *sta)
{
    note(&events.sta_connection, ap_index, bss ? bss->bssid : NULL,
         sta ? (int)sta->connect_status : 0);
    return RETURN_OK;
}

/* Shared body for void-returning registration APIs:
 * callback is ENABLE (default, installs the recorder) or NULL.
 */
#define REGISTER_VOID(fn, recorder)                                         \
    do {                                                                    \
        const char *mode = arg(a, "callback");                              \
        if (mode == NULL || !strcmp(mode, "ENABLE")) fn(recorder);          \
        else if (!strcmp(mode, "NULL")) fn(NULL);                           \
        else return BAD_ARGS;                                               \
        snprintf(out, cap, "callback: %s\n", mode ? mode : "ENABLE");      \
        return RETURN_OK;                                                   \
    } while (0)

/* Same for INT-returning registration APIs: the HAL status is reported. */
#define REGISTER_INT(fn, recorder)                                          \
    do {                                                                    \
        const char *mode = arg(a, "callback");                              \
        INT rc;                                                             \
        if (mode == NULL || !strcmp(mode, "ENABLE")) rc = fn(recorder);     \
        else if (!strcmp(mode, "NULL")) rc = fn(NULL);                      \
        else return BAD_ARGS;                                               \
        if (rc == RETURN_OK)                                                \
            snprintf(out, cap, "callback: %s\n", mode ? mode : "ENABLE");  \
        return rc;                                                          \
    } while (0)

/* ------------------------------------------------------------------ */
/* Lifecycle and capability                                            */
/* ------------------------------------------------------------------ */

/* COMMAND wifi_hal_pre_init| */
static INT call_wifi_hal_pre_init(const struct api_args *a, char *out, size_t cap)
{
    (void)a; (void)out; (void)cap;
    return wifi_hal_pre_init();
}

/* COMMAND wifi_hal_init| */
static INT call_wifi_hal_init(const struct api_args *a, char *out, size_t cap)
{
    (void)a; (void)out; (void)cap;
    return wifi_hal_init();
}

/* COMMAND wifi_hal_getHalCapability|?output-pointer */
static INT call_wifi_hal_getHalCapability(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_CAP"};
    static wifi_hal_capability_t hal_cap; /* large: keep off the stack */
    wifi_hal_capability_t *output = &hal_cap;
    int null_out = select_null_output(a, nulls, COUNT(nulls));
    size_t used = 0;
    UINT i, limit;
    INT rc;
    if (null_out == BAD_ARGS) return BAD_ARGS;
    if (null_out == 0) output = NULL;
    memset(&hal_cap, 0, sizeof(hal_cap));
    rc = wifi_hal_getHalCapability(output);
    if (rc != RETURN_OK || output == NULL) return rc;
    if (hal_cap.wifi_prop.numRadios == 0 ||
        hal_cap.wifi_prop.numRadios > MAX_NUM_RADIOS) {
        snprintf(out, cap,
                 "error: incomplete radio capabilities (num_radios=%u); "
                 "verify adapter pre-init, interface configuration and HAL provider\n",
                 hal_cap.wifi_prop.numRadios);
        return RETURN_ERR;
    }
    hal_cap.wifi_prop.manufacturer[DEFAULT_DEVICE_FIELD_LEN - 1] = 0;
    hal_cap.wifi_prop.manufacturerModel[DEFAULT_DEVICE_FIELD_LEN - 1] = 0;
    hal_cap.wifi_prop.software_version[DEFAULT_DEVICE_FIELD_LEN - 1] = 0;
    if (!append_text(out, cap, &used,
                     "version: %u.%u\nnum_radios: %u\nband_steering_supported: %d\n"
                     "bss_max_sta_allow: %u\nmanufacturer: %s\nmodel: %s\n"
                     "software_version: %s\n",
                     hal_cap.version.major, hal_cap.version.minor,
                     hal_cap.wifi_prop.numRadios, (int)hal_cap.BandSteeringSupported,
                     hal_cap.wifi_prop.BssMaxStaAllow, hal_cap.wifi_prop.manufacturer,
                     hal_cap.wifi_prop.manufacturerModel,
                     hal_cap.wifi_prop.software_version))
        return RETURN_ERR;
    limit = hal_cap.wifi_prop.numRadios;
    if (limit > MAX_NUM_RADIOS) limit = MAX_NUM_RADIOS;
    for (i = 0; i < limit; ++i) {
        const wifi_radio_capabilities_t *r = &hal_cap.wifi_prop.radiocap[i];
        char name[MAXIFACENAMESIZE];
        copy_text(name, sizeof(name), r->ifaceName);
        if (!append_text(out, cap, &used,
                         "radio[%u]: index=%u ifname=%s bands=%u band0=%u "
                         "max_vaps=%u auto_channel=%d dcs=%d zero_dfs=%d "
                         "present=%d wifi6=%d wifi7=%d\n",
                         i, r->index, name, r->numSupportedFreqBand,
                         (unsigned)r->band[0], r->maxNumberVAPs,
                         (int)r->autoChannelSupported, (int)r->DCSSupported,
                         (int)r->zeroDFSSupported,
                         (int)hal_cap.wifi_prop.radio_presence[i],
                         (int)r->wifi6_supported, (int)r->wifi7_supported))
            return RETURN_ERR;
    }
    return RETURN_OK;
}

/* COMMAND wifi_hal_getRadioTemperature|radio_index ?output-pointer */
static INT call_wifi_hal_getRadioTemperature(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_TEMPERATURE"};
    wifi_radioTemperature_t temperature;
    wifi_radioTemperature_t *output = &temperature;
    int null_out = select_null_output(a, nulls, COUNT(nulls));
    INT rc;
    NUM("radio_index", 0, UINT_MAX, radio);
    if (null_out == BAD_ARGS) return BAD_ARGS;
    if (null_out == 0) output = NULL;
    memset(&temperature, 0, sizeof(temperature));
    rc = wifi_hal_getRadioTemperature((wifi_radio_index_t)radio, output);
    if (rc == RETURN_OK && output != NULL)
        snprintf(out, cap, "radio_temperature: %u\n", temperature.radio_Temperature);
    return rc;
}

/* Emit one "name: value" line per traffic counter. */
#define STAT_UL(name) if (!append_text(out, cap, &used, #name ": %lu\n", (unsigned long)s.radio_##name)) return RETURN_ERR
#define STAT_I(name) if (!append_text(out, cap, &used, #name ": %d\n", (int)s.radio_##name)) return RETURN_ERR

/* ------------------------------------------------------------------ */
/* Radio                                                               */
/* ------------------------------------------------------------------ */

/* COMMAND wifi_hal_setRadioOperatingParameters|radio_index enable band
 *   auto_channel channel channel_width variant country_code
 *   operating_class dtim_period beacon_interval transmit_power
 * Exposed fields are required. Provider readback preserves unexposed members.
 * Explicit NULL-structure probes are forwarded directly to the HAL.
 * Enum fields take the target provider's numeric values.
 */
#if defined(__GNUC__)
extern INT wifi_getRadioOperatingParameters(wifi_radio_index_t,
    wifi_radio_operationParam_t *) __attribute__((weak));
#endif

/* Resolve the runtime symbol, not a guessed library name or on-disk symlink.
 * This is provenance only: it does not establish provider correctness or ABI
 * compatibility. Static/stripped providers may not expose useful symbol data. */
static const char *radio_symbol_provider(const char *name, const void *symbol)
{
    Dl_info info;
    void *resolved;
    if (!symbol) return "unavailable";
    /* A non-PIC function address may identify the executable's PLT entry.
     * Look past this executable: RTLD_DEFAULT can return the canonical PLT
     * address too. This dispatcher is compiled into the server executable.
     * Keep the address fallback for statically linked/hidden symbols. */
    resolved = dlsym(RTLD_NEXT, name);
    if (resolved) symbol = resolved;
    memset(&info, 0, sizeof(info));
    if (dladdr(symbol, &info) && info.dli_fname && *info.dli_fname)
        return info.dli_fname;
    return "unknown";
}

/* Never infer live radio indices from MAX_NUM_RADIOS alone. */
static INT operating_radio_ready(long radio, char *out, size_t cap,
                                 const wifi_radio_capabilities_t **selected)
{
    static wifi_hal_capability_t capabilities;
    INT rc;
    UINT i;
    memset(&capabilities, 0, sizeof(capabilities));
    rc = wifi_hal_getHalCapability(&capabilities);
    if (rc != RETURN_OK) return rc;
    if (!capabilities.wifi_prop.numRadios ||
        capabilities.wifi_prop.numRadios > MAX_NUM_RADIOS) {
        snprintf(out, cap, "error: incomplete radio capabilities; fix provider initialization before setting radio parameters\n");
        return RETURN_ERR;
    }
    for (i = 0; i < capabilities.wifi_prop.numRadios; ++i)
        if (capabilities.wifi_prop.radiocap[i].index == (UINT)radio &&
            capabilities.wifi_prop.radio_presence[i]) {
            if (selected) *selected = &capabilities.wifi_prop.radiocap[i];
            return RETURN_OK;
        }
    return BAD_ARGS;
}

/* COMMAND wifi_getRadioCaps|radio_index
 * Dispatcher compatibility view, NOT a call to an undeclared vendor symbol.
 * Data comes from the matching logical radio in wifi_hal_getHalCapability.
 */
static INT call_wifi_getRadioCaps(const struct api_args *a, char *out, size_t cap)
{
    const wifi_radio_capabilities_t *r = NULL;
    char name[MAXIFACENAMESIZE];
    size_t used = 0;
    UINT i;
    INT j, rc;
    RADIO_INDEX(radio);
    rc = operating_radio_ready(radio, out, cap, &r);
    if (rc != RETURN_OK) return rc;
    if (!r->numSupportedFreqBand || r->numSupportedFreqBand > MAX_NUM_FREQ_BAND) {
        snprintf(out, cap, "error: incomplete radio capabilities (frequency bands)\n");
        return RETURN_ERR;
    }
    for (i = 0; i < r->numSupportedFreqBand; ++i)
        if (r->channel_list[i].num_channels < 0 ||
            r->channel_list[i].num_channels > MAX_CHANNELS) {
            snprintf(out, cap, "error: invalid radio capability channel count\n");
            return RETURN_ERR;
        }
    copy_text(name, sizeof(name), r->ifaceName);
    if (!append_text(out, cap, &used,
            "capability_source: wifi_hal_getHalCapability\n"
            "radio_index: %u\nifname: %s\npresent: 1\nnum_bands: %u\n"
            "max_vaps: %u\nauto_channel_supported: %d\ndcs_supported: %d\n"
            "zero_dfs_supported: %d\nwifi6_supported: %d\nwifi7_supported: %d\n",
            r->index, name, r->numSupportedFreqBand, r->maxNumberVAPs,
            (int)r->autoChannelSupported, (int)r->DCSSupported,
            (int)r->zeroDFSSupported, (int)r->wifi6_supported,
            (int)r->wifi7_supported))
        return RETURN_ERR;
    for (i = 0; i < r->numSupportedFreqBand; ++i) {
        if (!append_text(out, cap, &used,
                "band[%u]: %u\nchannel_width_mask[%u]: %u\n"
                "variant_mask[%u]: %u\nchannels[%u]:",
                i, (unsigned)r->band[i], i, (unsigned)r->channelWidth[i],
                i, (unsigned)r->mode[i], i))
            return RETURN_ERR;
        for (j = 0; j < r->channel_list[i].num_channels; ++j)
            if (!append_text(out, cap, &used, "%s%d", j ? "," : " ",
                             r->channel_list[i].channels_list[j]))
                return RETURN_ERR;
        if (!append_text(out, cap, &used, "\n")) return RETURN_ERR;
    }
    return RETURN_OK;
}

static INT call_wifi_getRadioOperatingParameters(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_PARAM"};
    int p = select_null_output(a, nulls, COUNT(nulls));
    static wifi_radio_operationParam_t param;
    wifi_radio_operationParam_t *output = &param;
    size_t used = 0;
    INT rc;
    RADIO_INDEX(radio);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0) output = NULL;
    if (output != NULL) {
        rc = operating_radio_ready(radio, out, cap, NULL);
        if (rc != RETURN_OK) return rc;
    }
    if (!wifi_getRadioOperatingParameters) return HAL_UNAVAILABLE;
    memset(&param, 0, sizeof(param));
    rc = wifi_getRadioOperatingParameters((wifi_radio_index_t)radio, output);
    if (rc != RETURN_OK || output == NULL) return rc;
    if (!append_text(out, cap, &used,
        "enable: %u\nband: %u\nauto_channel: %u\nchannel: %u\n"
        "channel_width: %u\nvariant: %u\ncountry_code: %u\n"
        "operating_class: %u\ndtim_period: %u\nbeacon_interval: %u\ntransmit_power: %u\n",
        (unsigned)param.enable, (unsigned)param.band,
        (unsigned)param.autoChannelEnabled, param.channel,
        (unsigned)param.channelWidth, (unsigned)param.variant,
        (unsigned)param.countryCode, param.operatingClass, param.dtimPeriod,
        param.beaconInterval, param.transmitPower) ||
        !append_text(out, cap, &used,
            "radio_dispatch_contract: full-structure-snapshot-v2\n"
            "radio_setter_provider: %s\nradio_getter_provider: %s\n",
            radio_symbol_provider("wifi_hal_setRadioOperatingParameters",
                (const void *)wifi_hal_setRadioOperatingParameters),
            radio_symbol_provider("wifi_getRadioOperatingParameters",
                (const void *)wifi_getRadioOperatingParameters))) {
        snprintf(out, cap, "error: radio readback response too large\n");
        return RETURN_ERR;
    }
    return RETURN_OK;
}

static INT call_wifi_hal_setRadioOperatingParameters(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_PARAM"};
    int p = select_null_output(a, nulls, COUNT(nulls));
    static wifi_radio_operationParam_t param; /* large: keep off the stack */
    INT rc;
    RADIO_INDEX(radio);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0)
        return wifi_hal_setRadioOperatingParameters((wifi_radio_index_t)radio, NULL);
    NUM("enable", 0, 1, enable);
    NUM("band", 0, INT_MAX, band);
    NUM("auto_channel", 0, 1, auto_channel);
    NUM("channel", 0, 255, channel);
    NUM("channel_width", 0, INT_MAX, width);
    NUM("variant", 0, INT_MAX, variant);
    NUM("country_code", 0, wifi_countrycode_max - 1, country);
    /* Provider readback may report zero; allow exact snapshot restoration.
     * Regulatory validity remains the provider's responsibility. */
    NUM("operating_class", 0, 255, op_class);
    NUM("dtim_period", 1, 255, dtim);
    NUM("beacon_interval", 1, 65535, beacon);
    NUM("transmit_power", 0, 100, power);
    /* Band/width are single enum values; variant is a standards bitmask.
     * Band/channel/regulatory compatibility remains the provider's job. */
    if (band != WIFI_FREQUENCY_2_4_BAND && band != WIFI_FREQUENCY_5_BAND &&
        band != WIFI_FREQUENCY_5L_BAND && band != WIFI_FREQUENCY_5H_BAND &&
        band != WIFI_FREQUENCY_6_BAND && band != WIFI_FREQUENCY_60_BAND)
        return BAD_ARGS;
    if (width != WIFI_CHANNELBANDWIDTH_20MHZ && width != WIFI_CHANNELBANDWIDTH_40MHZ &&
        width != WIFI_CHANNELBANDWIDTH_80MHZ && width != WIFI_CHANNELBANDWIDTH_160MHZ &&
        width != WIFI_CHANNELBANDWIDTH_80_80MHZ && width != WIFI_CHANNELBANDWIDTH_320MHZ)
        return BAD_ARGS;
    if (!variant || (variant & ~(WIFI_80211_VARIANT_A | WIFI_80211_VARIANT_B |
            WIFI_80211_VARIANT_G | WIFI_80211_VARIANT_N | WIFI_80211_VARIANT_H |
            WIFI_80211_VARIANT_AC | WIFI_80211_VARIANT_AD | WIFI_80211_VARIANT_AX |
            WIFI_80211_VARIANT_BE | WIFI_80211_VARIANT_BN)))
        return BAD_ARGS;
    if (!auto_channel && !channel) return BAD_ARGS;
    if (band == WIFI_FREQUENCY_2_4_BAND &&
        (channel > 14 ||
         (width != WIFI_CHANNELBANDWIDTH_20MHZ && width != WIFI_CHANNELBANDWIDTH_40MHZ) ||
         (variant & (WIFI_80211_VARIANT_A | WIFI_80211_VARIANT_AC | WIFI_80211_VARIANT_AD))))
        return BAD_ARGS;
    if ((band == WIFI_FREQUENCY_5_BAND || band == WIFI_FREQUENCY_5L_BAND ||
         band == WIFI_FREQUENCY_5H_BAND) &&
        (variant & (WIFI_80211_VARIANT_B | WIFI_80211_VARIANT_G | WIFI_80211_VARIANT_AD)))
        return BAD_ARGS;
    rc = operating_radio_ready(radio, out, cap, NULL);
    if (rc != RETURN_OK) return rc;
    if (!wifi_getRadioOperatingParameters) return HAL_UNAVAILABLE;
    /* Preserve provider-owned nested members; never fabricate a zero baseline. */
    memset(&param, 0, sizeof(param));
    rc = wifi_getRadioOperatingParameters((wifi_radio_index_t)radio, &param);
    if (rc != RETURN_OK) {
        snprintf(out, cap,
                 "error: wifi_getRadioOperatingParameters failed "
                 "(radio=%ld, status=%d); no radio setter call made\n",
                 (long)radio, (int)rc);
        return rc;
    }
    if (param.band != (wifi_freq_bands_t)band) return BAD_ARGS;
    param.enable = (BOOL)enable;
    param.band = (wifi_freq_bands_t)band;
    param.autoChannelEnabled = (BOOL)auto_channel;
    param.channel = (UINT)channel;
    param.channelWidth = (wifi_channelBandwidth_t)width;
    param.variant = (wifi_ieee80211Variant_t)variant;
    param.countryCode = (wifi_countrycode_type_t)country;
    param.operatingClass = (UINT)op_class;
    param.dtimPeriod = (UINT)dtim;
    param.beaconInterval = (UINT)beacon;
    param.transmitPower = (UINT)power;
    rc = wifi_hal_setRadioOperatingParameters((wifi_radio_index_t)radio, &param);
    if (rc != RETURN_OK)
        snprintf(out, cap,
                 "error: wifi_hal_setRadioOperatingParameters failed "
                 "(radio=%ld, country_code=%ld, channel=%ld, operating_class=%ld, "
                 "status=%d); check provider/platform logs for regulatory or driver errors\n",
                 (long)radio, (long)country, (long)channel, (long)op_class, (int)rc);
    return rc;
}

/* COMMAND wifi_hal_getScanResults|radio_index ?channel ?band ?output-pointer
 * channel/band select a single-channel result set; omit both for all.
 * The HAL allocates the BSS array; this adapter releases it with free().
 */
static INT call_wifi_hal_getScanResults(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_BSS", "NULL_NUM_BSS", "NULL_CHANNEL"};
    wifi_channel_t channel = {0, WIFI_FREQUENCY_2_4_BAND};
    wifi_channel_t *channel_in = NULL;
    wifi_bss_info_t *bss = NULL;
    UINT num_bss = 0, i;
    wifi_bss_info_t **bss_output = &bss;
    UINT *count_output = &num_bss;
    long chan = 0, band = WIFI_FREQUENCY_2_4_BAND;
    int null_out = select_null_output(a, nulls, COUNT(nulls));
    int null_both = arg(a, "output-pointer") &&
                    !strcmp(arg(a, "output-pointer"), "NULL");
    size_t used = 0;
    INT rc;
    NUM("radio_index", 0, UINT_MAX, radio);
    if (null_out == BAD_ARGS) return BAD_ARGS;
    OPT_NUM("channel", 0, INT_MAX, chan);
    OPT_NUM("band", 0, INT_MAX, band);
    if (arg(a, "channel") || arg(a, "band")) {
        channel.channel = (INT)chan;
        channel.band = (wifi_freq_bands_t)band;
        channel_in = &channel;
    }
    if (null_out == 2) channel_in = NULL;
    if (null_both || null_out == 0) bss_output = NULL;
    if (null_both || null_out == 1) count_output = NULL;
    rc = wifi_hal_getScanResults((wifi_radio_index_t)radio, channel_in,
                                 bss_output, count_output);
    if (rc != RETURN_OK) { free(bss); return rc; }
    if (bss_output == NULL || count_output == NULL) {
        free(bss);
        return rc; /* Do not serialize outputs for NULL-pointer probes. */
    }
    if (!append_text(out, cap, &used, "count: %u\n", num_bss)) rc = RETURN_ERR;
    for (i = 0; rc == RETURN_OK && bss != NULL && i < num_bss; ++i) {
        char mac[18], ssid[sizeof(ssid_t) + 1];
        format_mac(bss[i].bssid, mac);
        memcpy(ssid, bss[i].ssid, sizeof(ssid_t));
        ssid[sizeof(ssid_t)] = 0;
        if (!append_text(out, cap, &used,
                         "bss[%u]: bssid=%s ssid=%s rssi=%d freq=%u band=%u "
                         "chan_util=%u noise=%d snr=%d stations=%u\n",
                         i, mac, ssid, bss[i].rssi, bss[i].freq,
                         (unsigned)bss[i].oper_freq_band, bss[i].chan_utilization,
                         bss[i].noise, bss[i].snr, bss[i].station_cnt))
            rc = RETURN_ERR;
    }
    free(bss);
    return rc;
}

#define SCAN_CHANNEL_CAPACITY 64

/* Validate the wire representation, not a device-specific channel plan. */
static int parse_scan_channels(const char *text, UINT *channels, size_t cap)
{
    int i, count;
    if (!text) return 0; /* omitted list selects the provider's full scan */
    count = parse_uint_list(text, channels, cap);
    if (count < 0) return -1;
    for (i = 0; i < count; ++i)
        if (!channels[i] || channels[i] > 255) return -1;
    return count;
}

/* COMMAND wifi_hal_startNeighborScan|ap_index scan_mode dwell_time ?chan_num ?chan_list
 * chan_list is comma-separated; omit it for a full scan (chan_num=0).
 * chan_num defaults to the parsed list count and must match it when supplied.
 */
static INT call_wifi_hal_startNeighborScan(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_CHANNELS"};
    int p = select_null_output(a, nulls, COUNT(nulls));
    UINT channels[SCAN_CHANNEL_CAPACITY];
    int count = 0;
    (void)out; (void)cap;
    AP_INDEX(ap);
    NUM("scan_mode", WIFI_RADIO_SCAN_MODE_NONE, WIFI_RADIO_SCAN_MODE_SELECT_CHANNELS, mode);
    NUM("dwell_time", 0, INT_MAX, dwell);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0 || (arg(a, "chan_list") && !strcmp(arg(a, "chan_list"), "NULL"))) {
        long n = 0;
        OPT_NUM("chan_num", 0, UINT_MAX, n);
        return wifi_hal_startNeighborScan((INT)ap, (wifi_neighborScanMode_t)mode,
                                          (INT)dwell, (UINT)n, NULL);
    }
    count = parse_scan_channels(arg(a, "chan_list"), channels, COUNT(channels));
    if (count < 0 || !explicit_size_matches(a, "chan_num", count)) return BAD_ARGS;
    return wifi_hal_startNeighborScan((INT)ap, (wifi_neighborScanMode_t)mode, (INT)dwell,
                                  (UINT)count, count ? channels : NULL);
}

/* COMMAND wifi_hal_scanResults_callback_register|?callback */
static INT call_wifi_hal_scanResults_callback_register(const struct api_args *a, char *out, size_t cap)
{
    REGISTER_VOID(wifi_hal_scanResults_callback_register, on_scan_results);
}

/* ------------------------------------------------------------------ */
/* VAP                                                                 */
/* ------------------------------------------------------------------ */

static int format_vap_map(char *out, size_t cap, const wifi_vap_info_map_t *map)
{
    size_t used = 0;
    unsigned int i, limit = map->num_vaps;
    if (limit > MAX_NUM_VAP_PER_RADIO) limit = MAX_NUM_VAP_PER_RADIO;
    if (!append_text(out, cap, &used, "num_vaps: %u\n", map->num_vaps)) return 0;
    for (i = 0; i < limit; ++i) {
        const wifi_vap_info_t *v = &map->vap_array[i];
        char name[sizeof(wifi_vap_name_t)], bridge[WIFI_BRIDGE_NAME_LEN];
        char ssid[sizeof(ssid_t) + 1];
        int enabled;
        copy_text(name, sizeof(name), v->vap_name);
        copy_text(bridge, sizeof(bridge), v->bridge_name);
        if (v->vap_mode == wifi_vap_mode_sta) {
            memcpy(ssid, v->u.sta_info.ssid, sizeof(ssid_t));
            enabled = v->u.sta_info.enabled;
        } else {
            memcpy(ssid, v->u.bss_info.ssid, sizeof(ssid_t));
            enabled = v->u.bss_info.enabled;
        }
        ssid[sizeof(ssid_t)] = 0;
        if (!append_text(out, cap, &used,
                         "vap[%u]: index=%u name=%s radio=%u bridge=%s mode=%d "
                         "enabled=%d ssid=%s\n",
                         i, v->vap_index, name, v->radio_index, bridge,
                         (int)v->vap_mode, enabled, ssid))
            return 0;
    }
    return 1;
}

/* COMMAND wifi_hal_getRadioVapInfoMap|radio_index ?output-pointer */
static int valid_provider_vap_map(const wifi_vap_info_map_t *map, unsigned radio)
{
    unsigned i, j;
    if (!map->num_vaps || map->num_vaps > MAX_NUM_VAP_PER_RADIO) return 0;
    for (i = 0; i < map->num_vaps; ++i) {
        const wifi_vap_info_t *v = &map->vap_array[i];
        if (v->radio_index != radio ||
            v->vap_index >= MAX_NUM_RADIOS * MAX_NUM_VAP_PER_RADIO ||
            !v->vap_name[0] ||
            !memchr(v->vap_name, 0, sizeof(v->vap_name)) ||
            !memchr(v->bridge_name, 0, sizeof(v->bridge_name)) ||
            (v->vap_mode != wifi_vap_mode_ap && v->vap_mode != wifi_vap_mode_sta))
            return 0;
        for (j = 0; j < i; ++j)
            if (v->vap_index == map->vap_array[j].vap_index ||
                !strcmp(v->vap_name, map->vap_array[j].vap_name)) return 0;
    }
    return 1;
}

static INT call_wifi_hal_getRadioVapInfoMap(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_MAP"};
    static wifi_vap_info_map_t map; /* large: keep off the stack */
    wifi_vap_info_map_t *output = &map;
    int null_out = select_null_output(a, nulls, COUNT(nulls));
    INT rc;
    NUM("radio_index", 0, UINT_MAX, radio);
    if (null_out == BAD_ARGS) return BAD_ARGS;
    if (null_out == 0) output = NULL;
    memset(&map, 0, sizeof(map));
    rc = wifi_hal_getRadioVapInfoMap((wifi_radio_index_t)radio, output);
    if (rc == RETURN_OK && output != NULL && !valid_provider_vap_map(&map, (unsigned)radio)) {
        snprintf(out, cap, "error: incomplete provider VAP map; verify provider deployment and matching HAL headers/ABI\n");
        return RETURN_ERR;
    }
    if (rc == RETURN_OK && output != NULL && !format_vap_map(out, cap, &map)) return RETURN_ERR;
    return rc;
}

static int parse_post_init_vaps(const char *text, wifi_radio_index_t radio,
                                wifi_vap_info_map_t *map);

/* COMMAND wifi_hal_createVAP|radio_index vap-map
 * Mapping inputs select live configurations; they are not complete HAL inputs.
 * Use operational JSON to supply new SSIDs and security settings.
 */
static INT call_wifi_hal_createVAP(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_MAP"};
    int p = select_null_output(a, nulls, COUNT(nulls));
    static wifi_vap_info_map_t map; /* large: keep off the stack */
    static wifi_vap_info_map_t baseline;
    const char *supplied = arg(a, "vap-map");
    unsigned i, j;
    INT rc;
    RADIO_INDEX(radio);
    if (p == BAD_ARGS) return BAD_ARGS;
    if (p == 0 || (supplied && !strcmp(supplied, "NULL")))
        return wifi_hal_createVAP((wifi_radio_index_t)radio, NULL);
    memset(&map, 0, sizeof(map));
    if (!supplied ||
        !parse_post_init_vaps(supplied, (wifi_radio_index_t)radio, &map))
        return BAD_ARGS;
    memset(&baseline, 0, sizeof(baseline));
    rc = wifi_hal_getRadioVapInfoMap((wifi_radio_index_t)radio, &baseline);
    if (rc != RETURN_OK) {
        snprintf(out, cap, "error: createVAP provider readback failed; no createVAP call made\n");
        goto done;
    }
    if (!valid_provider_vap_map(&baseline, (unsigned)radio)) goto incomplete;
    for (i = 0; i < map.num_vaps; ++i) {
        wifi_vap_info_t *requested = &map.vap_array[i];
        char bridge[sizeof(requested->bridge_name)];
        copy_text(bridge, sizeof(bridge), requested->bridge_name);
        for (j = 0; j < baseline.num_vaps; ++j)
            if (baseline.vap_array[j].vap_index == requested->vap_index) break;
        if (j == baseline.num_vaps ||
            baseline.vap_array[j].vap_mode != requested->vap_mode ||
            strcmp(baseline.vap_array[j].vap_name, requested->vap_name))
            goto incomplete;
        *requested = baseline.vap_array[j];
        if (bridge[0])
            copy_text(requested->bridge_name, sizeof(requested->bridge_name), bridge);
        /* STA credentials use a different union: require operational support
         * rather than accidentally interpreting them as AP configuration. */
        if (requested->vap_mode != wifi_vap_mode_ap) goto incomplete;
        {
            const wifi_front_haul_bss_t *b = &requested->u.bss_info;
            if (!requested->bridge_name[0] || !b->ssid[0] ||
                !memchr(b->ssid, 0, sizeof(b->ssid)) || !b->security.mode)
                goto incomplete;
            if ((b->security.mode == wifi_security_mode_wpa2_personal ||
                 b->security.mode == wifi_security_mode_wpa3_personal ||
                 b->security.mode == wifi_security_mode_wpa3_transition) &&
                (!b->security.u.key.key[0] ||
                 !memchr(b->security.u.key.key, 0, sizeof(b->security.u.key.key))))
                goto incomplete;
        }
    }
    rc = wifi_hal_createVAP((wifi_radio_index_t)radio, &map);
    goto done;
incomplete:
    snprintf(out, cap,
             "error: incomplete or mismatched createVAP configuration; supply operational AP JSON with valid SSID, bridge and security; no createVAP call made\n");
    rc = BAD_ARGS;
done:
    memset(&map, 0, sizeof(map));
    memset(&baseline, 0, sizeof(baseline));
    return rc;
}

#include "onewifi_vap_inputs.inc"

/* Operational AP input: copy a verified provider baseline, then replace the
 * explicitly supplied settings. One AP per request; other VAPs are not sent.
 * Never print credentials. Compact mapping-only requests above remain legacy.
 */
static INT call_configure_ap(const struct api_args *a, char *out, size_t cap,
                             int post_init)
{
    static wifi_vap_info_map_t requested, baseline;
    wifi_vap_info_t *v = NULL;
    wifi_front_haul_bss_t *b;
    const char *ssid = arg(a, "ssid"), *key = arg(a, "passphrase");
    const char *map_error = "invalid provider VAP count";
    char map_detail[512] = {0};
    unsigned selected_entry = 0;
    size_t length;
    unsigned i, j;
    INT rc;
    snprintf(out, cap, "error: stage=input_validation invalid AP scalar or security combination; no HAL configuration call made\n");
    RADIO_INDEX(radio);
    NUM("enabled", 0, 1, enabled);
    NUM("showSsid", 0, 1, visible);
    NUM("isolation", 0, 1, isolated);
    NUM("bssMaxSta", 1, UINT_MAX, max_sta);
    NUM("wmm_enabled", 0, 1, wmm);
    NUM("UAPSDEnabled", 0, 1, uapsd);
    NUM("mac_filter_enable", 0, 1, filter);
    NUM("mac_filter_mode", wifi_mac_filter_mode_black_list,
        wifi_mac_filter_mode_white_list, policy);
    NUM("security_mode", 1, INT_MAX, mode);
    NUM("encr", wifi_encryption_none, wifi_encryption_aes_tkip, encr);
    NUM("mfp", wifi_mfp_cfg_disabled, wifi_mfp_cfg_required, mfp);
    NUM("key_type", wifi_security_key_type_psk, wifi_security_key_type_psk_sae, type);
    if (!ssid || !*ssid || strlen(ssid) >= sizeof(ssid_t) || !key ||
        (uapsd && !wmm)) return BAD_ARGS;
    length = strlen(key);
    switch (mode) {
    case wifi_security_mode_none:
        if (encr != wifi_encryption_none || mfp != wifi_mfp_cfg_disabled ||
            length || type != wifi_security_key_type_psk) return BAD_ARGS;
        break;
    case wifi_security_mode_enhanced_open:
        if (encr != wifi_encryption_aes || mfp != wifi_mfp_cfg_required ||
            length || type != wifi_security_key_type_psk) return BAD_ARGS;
        break;
    case wifi_security_mode_wpa2_personal:
        if (encr != wifi_encryption_aes && encr != wifi_encryption_aes_tkip)
            return BAD_ARGS;
        if (type == wifi_security_key_type_psk) {
            if (length != 64) return BAD_ARGS;
            for (i = 0; i < length; ++i) if (hex_value(key[i]) < 0) return BAD_ARGS;
        } else if (type != wifi_security_key_type_pass || length < 8 || length > 63)
            return BAD_ARGS;
        break;
    case wifi_security_mode_wpa3_personal:
        if (encr != wifi_encryption_aes || mfp != wifi_mfp_cfg_required ||
            type != wifi_security_key_type_sae || !length || length > 63)
            return BAD_ARGS;
        break;
    case wifi_security_mode_wpa3_transition:
        if (encr != wifi_encryption_aes || mfp == wifi_mfp_cfg_disabled ||
            type != wifi_security_key_type_psk_sae || length < 8 || length > 63)
            return BAD_ARGS;
        break;
    default:
        return BAD_ARGS; /* Enterprise/WEP require a separate credential schema. */
    }
    snprintf(out, cap, "error: stage=vap_parse expected one index:ap:name:bridge entry; no HAL configuration call made\n");
    memset(&requested, 0, sizeof(requested));
    if (!parse_post_init_vaps(arg(a, "vap-map"), (wifi_radio_index_t)radio, &requested) ||
        requested.num_vaps != 1 || requested.vap_array[0].vap_mode != wifi_vap_mode_ap)
        return BAD_ARGS;
#if !defined(ONEWIFI_HAVE_INTF_OFFLOAD_TYPE) || !ONEWIFI_HAVE_INTF_OFFLOAD_TYPE
    if (has_key(a, "intf_offload_type")) {
        snprintf(out, cap,
                 "error: stage=capability_validation field=intf_offload_type unavailable in dispatcher build; "
                 "no HAL configuration call made\n");
        return BAD_ARGS;
    }
#endif
    memset(&baseline, 0, sizeof(baseline));
    rc = wifi_hal_getRadioVapInfoMap((wifi_radio_index_t)radio, &baseline);
    if (rc != RETURN_OK) {
        snprintf(out, cap,
                 "error: stage=provider_readback wifi_hal_getRadioVapInfoMap failed (radio=%ld, status=%d); "
                 "no %s call made\n",
                 (long)radio, (int)rc, post_init ? "post_init" : "createVAP");
        memset(&requested, 0, sizeof(requested));
        memset(&baseline, 0, sizeof(baseline));
        return rc;
    }
    /* Only map metadata is reported: never dump nested settings/credentials.
     * Strings are inspected for termination before any diagnostic prints them.
     */
#define MAP_REQUIRE(condition, ...) do { \
    if (!(condition)) { \
        snprintf(map_detail, sizeof(map_detail), __VA_ARGS__); \
        goto malformed; \
    } \
} while (0)
    MAP_REQUIRE(baseline.num_vaps && baseline.num_vaps <= MAX_NUM_VAP_PER_RADIO,
                "field=num_vaps actual=%u expected=1..%u",
                (unsigned)baseline.num_vaps, (unsigned)MAX_NUM_VAP_PER_RADIO);
    for (i = 0; i < baseline.num_vaps; ++i) {
        wifi_vap_info_t *candidate = &baseline.vap_array[i];
        map_error = "provider entry belongs to a different radio";
        MAP_REQUIRE(candidate->radio_index == (UINT)radio,
                    "entry=%u field=radio_index actual=%u expected=%u",
                    i, (unsigned)candidate->radio_index, (unsigned)radio);
        map_error = "provider entry has invalid index, name, bridge string or mode";
        MAP_REQUIRE(candidate->vap_index < MAX_NUM_RADIOS * MAX_NUM_VAP_PER_RADIO,
                    "entry=%u field=vap_index actual=%u expected=0..%u",
                    i, (unsigned)candidate->vap_index,
                    (unsigned)(MAX_NUM_RADIOS * MAX_NUM_VAP_PER_RADIO - 1));
        MAP_REQUIRE(candidate->vap_name[0],
                    "entry=%u field=vap_name actual=empty expected=nonempty", i);
        MAP_REQUIRE(memchr(candidate->vap_name, 0, sizeof(candidate->vap_name)),
                    "entry=%u field=vap_name actual=unterminated capacity=%u",
                    i, (unsigned)sizeof(candidate->vap_name));
        MAP_REQUIRE(memchr(candidate->bridge_name, 0, sizeof(candidate->bridge_name)),
                    "entry=%u field=bridge_name actual=unterminated capacity=%u",
                    i, (unsigned)sizeof(candidate->bridge_name));
        MAP_REQUIRE(candidate->vap_mode == wifi_vap_mode_ap ||
                    candidate->vap_mode == wifi_vap_mode_sta,
                    "entry=%u field=vap_mode actual=%d expected=ap(%d)|sta(%d)",
                    i, (int)candidate->vap_mode,
                    (int)wifi_vap_mode_ap, (int)wifi_vap_mode_sta);
        map_error = "provider map contains duplicate VAP indices or names";
        for (j = 0; j < i; ++j) {
            MAP_REQUIRE(candidate->vap_index != baseline.vap_array[j].vap_index,
                        "entry=%u field=vap_index actual=%u duplicate_of_entry=%u",
                        i, (unsigned)candidate->vap_index, j);
            MAP_REQUIRE(strcmp(candidate->vap_name, baseline.vap_array[j].vap_name),
                        "entry=%u field=vap_name actual=%.64s duplicate_of_entry=%u",
                        i, candidate->vap_name, j);
        }
        if (candidate->vap_index == requested.vap_array[0].vap_index) {
            v = candidate;
            selected_entry = i;
        }
    }
    map_error = "requested VAP index is absent from the provider map";
    MAP_REQUIRE(v, "field=vap_index requested=%u actual=not_found",
                (unsigned)requested.vap_array[0].vap_index);
    map_error = "requested VAP name or mode differs from the provider";
    MAP_REQUIRE(v->vap_mode == wifi_vap_mode_ap,
                "entry=%u field=vap_mode actual=%d expected=ap(%d)",
                selected_entry, (int)v->vap_mode, (int)wifi_vap_mode_ap);
    MAP_REQUIRE(!strcmp(v->vap_name, requested.vap_array[0].vap_name),
                "entry=%u field=vap_name actual=%.64s expected=%.64s",
                selected_entry, v->vap_name, requested.vap_array[0].vap_name);
#undef MAP_REQUIRE
    /* Bridge is an explicit configuration override, not VAP identity.
     * Keep the provider's remaining state, including nested HAL structures.
     */
    {
        char bridge[sizeof(requested.vap_array[0].bridge_name)];
        copy_text(bridge, sizeof(bridge), requested.vap_array[0].bridge_name);
        requested.vap_array[0] = *v;
        if (bridge[0])
            copy_text(requested.vap_array[0].bridge_name,
                      sizeof(requested.vap_array[0].bridge_name), bridge);
    }
    if (!requested.vap_array[0].bridge_name[0]) {
        snprintf(out, cap,
                 "error: AP bridge is empty in request and provider map "
                 "(radio=%ld, vap=%u); supply an explicit bridge in vap-map; "
                 "no %s call made\n",
                 (long)radio, (unsigned)requested.vap_array[0].vap_index,
                 post_init ? "post_init" : "createVAP");
        memset(&requested, 0, sizeof(requested));
        memset(&baseline, 0, sizeof(baseline));
        return BAD_ARGS;
    }
    b = &requested.vap_array[0].u.bss_info;
    /* Validate optional scalars before mutating the provider copy. Nested
     * interworking, WPS and MLD structures remain intact from readback.
     */
    snprintf(out, cap, "error: stage=optional_input_validation invalid AP/security scalar; no HAL configuration call made\n");
#define AP_SCALAR(field, low, high) do { \
    long value; \
    if (has_key(a, #field)) { \
        if (!number(a, #field, low, high, &value)) return BAD_ARGS; \
        b->field = value; \
    } \
} while (0)
#define SEC_SCALAR(field, low, high) do { \
    long value; \
    if (has_key(a, #field)) { \
        if (!number(a, #field, low, high, &value)) return BAD_ARGS; \
        b->security.field = value; \
    } \
} while (0)
    AP_SCALAR(mgmtPowerControl, INT_MIN, INT_MAX);
    AP_SCALAR(bssTransitionActivated, 0, 1);
    AP_SCALAR(nbrReportActivated, 0, 1);
    AP_SCALAR(wmmNoAck, 0, 1);
    AP_SCALAR(bssHotspot, 0, 1);
    AP_SCALAR(wpsPushButton, 0, 1);
    AP_SCALAR(network_initiated_greylist, 0, 1);
    AP_SCALAR(mcast2ucast, 0, 1);
    AP_SCALAR(connected_building_enabled, 0, 1);
    AP_SCALAR(mdu_enabled, 0, 1);
    AP_SCALAR(mbo_enabled, 0, 1);
    SEC_SCALAR(wpa3_transition_disable, 0, 1);
    SEC_SCALAR(rekey_interval, 0, UINT_MAX);
    SEC_SCALAR(strict_rekey, 0, 1);
    SEC_SCALAR(eapol_key_timeout, 0, UINT_MAX);
    SEC_SCALAR(eapol_key_retries, 0, UINT_MAX);
    SEC_SCALAR(eap_identity_req_timeout, 0, UINT_MAX);
    SEC_SCALAR(eap_identity_req_retries, 0, UINT_MAX);
    SEC_SCALAR(eap_req_timeout, 0, UINT_MAX);
    SEC_SCALAR(eap_req_retries, 0, UINT_MAX);
    SEC_SCALAR(disable_pmksa_caching, 0, 1);
#undef AP_SCALAR
#undef SEC_SCALAR
    if (!apply_vap_inputs(a, &requested.vap_array[0])) return BAD_ARGS;
    copy_text(b->ssid, sizeof(b->ssid), ssid);
    b->enabled = enabled;
    b->showSsid = visible;
    b->isolation = isolated;
    b->bssMaxSta = max_sta;
    b->wmm_enabled = wmm;
    b->UAPSDEnabled = uapsd;
    b->mac_filter_enable = filter;
    b->mac_filter_mode = (wifi_mac_filter_mode_t)policy;
    b->security.mode = (wifi_security_modes_t)mode;
    b->security.encr = (wifi_encryption_method_t)encr;
#ifdef WIFI_HAL_VERSION_3
    b->security.mfp = (wifi_mfp_cfg_t)mfp;
#else
    copy_text(b->security.mfpConfig, sizeof(b->security.mfpConfig),
              mfp == wifi_mfp_cfg_required ? "Required" :
              mfp == wifi_mfp_cfg_optional ? "Optional" : "Disabled");
#endif
    memset(&b->security.u, 0, sizeof(b->security.u));
    b->security.u.key.type = (wifi_security_key_type_t)type;
    copy_text(b->security.u.key.key, sizeof(b->security.u.key.key), key);
    snprintf(out, cap,
             "diagnostic: stage=hal_call entry=%u vap=%u radio=%u bridge=%.64s\n",
             selected_entry, (unsigned)requested.vap_array[0].vap_index,
             (unsigned)requested.vap_array[0].radio_index,
             requested.vap_array[0].bridge_name);
    rc = post_init ? wifi_hal_post_init(&requested)
                   : wifi_hal_createVAP((wifi_radio_index_t)radio, &requested);
    if (rc != RETURN_OK)
        snprintf(out, cap, "error: stage=hal_call %s failed (radio=%ld, status=%d)\n",
                 post_init ? "wifi_hal_post_init" : "wifi_hal_createVAP",
                 (long)radio, (int)rc);
    memset(&requested, 0, sizeof(requested));
    memset(&baseline, 0, sizeof(baseline));
    return rc;
malformed:
    snprintf(out, cap,
             "error: incomplete or mismatched provider VAP map "
             "(radio=%ld, vap=%u, num_vaps=%u): %s; %s; no %s call made\n",
             (long)radio, (unsigned)requested.vap_array[0].vap_index,
             (unsigned)baseline.num_vaps, map_error, map_detail,
             post_init ? "post_init" : "createVAP");
    {
        size_t used = strlen(out);
        append_text(out, cap, &used,
                    "diagnostic: stage=provider_map_validation sizeof_map=%u sizeof_vap=%u max_vaps=%u\n",
                    (unsigned)sizeof(baseline), (unsigned)sizeof(baseline.vap_array[0]),
                    (unsigned)MAX_NUM_VAP_PER_RADIO);
        for (i = 0; i < baseline.num_vaps && i < MAX_NUM_VAP_PER_RADIO; ++i) {
            const wifi_vap_info_t *entry = &baseline.vap_array[i];
            /* Reserve space for the complete input schema appended by JSON dispatch. */
            if (used + 350 + 3072 >= cap) {
                append_text(out, cap, &used, "diagnostic: provider entries truncated at entry=%u\n", i);
                break;
            }
            append_text(out, cap, &used,
                        "provider.entry[%u]: vap_index=%u radio_index=%u vap_mode=%d "
                        "vap_name=%.64s bridge_name=%.64s\n",
                        i, (unsigned)entry->vap_index, (unsigned)entry->radio_index,
                        (int)entry->vap_mode,
                        memchr(entry->vap_name, 0, sizeof(entry->vap_name)) ?
                            entry->vap_name : "<unterminated>",
                        memchr(entry->bridge_name, 0, sizeof(entry->bridge_name)) ?
                            entry->bridge_name : "<unterminated>");
        }
    }
    memset(&requested, 0, sizeof(requested));
    memset(&baseline, 0, sizeof(baseline));
    return RETURN_ERR;
}

/* ------------------------------------------------------------------ */
/* Access control / client management                                  */
/* ------------------------------------------------------------------ */

/* COMMAND wifi_hal_addApAclDevice|ap_index mac */
static INT call_wifi_hal_addApAclDevice(const struct api_args *a, char *out, size_t cap)
{
    mac_address_t mac;
    char text[18];
    (void)out; (void)cap;
    NUM("ap_index", INT_MIN, INT_MAX, ap);
    if (!arg(a, "mac") || !strcmp(arg(a, "mac"), "NULL"))
        return wifi_hal_addApAclDevice((INT)ap, NULL);
    if (!parse_mac(arg(a, "mac"), mac)) return BAD_ARGS;
    copy_text(text, sizeof(text), arg(a, "mac"));
    (void)mac;
    return wifi_hal_addApAclDevice((INT)ap, text);
}

/* COMMAND wifi_hal_delApAclDevice|ap_index mac */
static INT call_wifi_hal_delApAclDevice(const struct api_args *a, char *out, size_t cap)
{
    mac_address_t mac;
    char text[18];
    (void)out; (void)cap;
    NUM("ap_index", INT_MIN, INT_MAX, ap);
    if (!arg(a, "mac") || !strcmp(arg(a, "mac"), "NULL"))
        return wifi_hal_delApAclDevice((INT)ap, NULL);
    if (!parse_mac(arg(a, "mac"), mac)) return BAD_ARGS;
    copy_text(text, sizeof(text), arg(a, "mac"));
    (void)mac;
    return wifi_hal_delApAclDevice((INT)ap, text);
}

/* COMMAND wifi_hal_kickAssociatedDevice|ap_index mac */
static INT call_wifi_hal_kickAssociatedDevice(const struct api_args *a, char *out, size_t cap)
{
    mac_address_t mac;
    char text[18];
    (void)out; (void)cap;
    NUM("ap_index", INT_MIN, INT_MAX, ap);
    if (!arg(a, "mac") || !strcmp(arg(a, "mac"), "NULL"))
        return wifi_hal_kickAssociatedDevice((INT)ap, NULL);
    if (!parse_mac(arg(a, "mac"), mac)) return BAD_ARGS;
    copy_text(text, sizeof(text), arg(a, "mac"));
    (void)text;
    return wifi_hal_kickAssociatedDevice((INT)ap, mac);
}

/* COMMAND wifi_hal_delApAclDevices|ap_index */
static INT call_wifi_hal_delApAclDevices(const struct api_args *a, char *out, size_t cap)
{
    (void)out; (void)cap;
    NUM("ap_index", INT_MIN, INT_MAX, ap);
    return wifi_hal_delApAclDevices((INT)ap);
}

/* COMMAND wifi_hal_setApMacAddressControlMode|ap_index mode */
static INT call_wifi_hal_setApMacAddressControlMode(const struct api_args *a, char *out, size_t cap)
{
    (void)out; (void)cap;
    NUM("ap_index", INT_MIN, INT_MAX, ap);
    NUM("mode", INT_MIN, INT_MAX, mode);
    return wifi_hal_setApMacAddressControlMode((INT)ap, (INT)mode);
}

/* ------------------------------------------------------------------ */
/* WPS and management frame power                                      */
/* ------------------------------------------------------------------ */

/* COMMAND wifi_hal_setApWpsButtonPush|ap_index */
static INT call_wifi_hal_setApWpsButtonPush(const struct api_args *a, char *out, size_t cap)
{
    (void)out; (void)cap;
    AP_INDEX(ap);
    return wifi_hal_setApWpsButtonPush((INT)ap);
}

static INT call_wifi_hal_setApWpsCancel(const struct api_args *a, char *out, size_t cap)
{
    (void)out; (void)cap;
    AP_INDEX(ap);
    return wifi_hal_setApWpsCancel((INT)ap);
}

/* COMMAND wifi_hal_setApWpsPin|ap_index wps_pin ?output-pointer */
static INT call_wifi_hal_setApWpsPin(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_PIN"};
    char pin[16];
    int null_out = select_null_output(a, nulls, COUNT(nulls));
    (void)out; (void)cap;
    NUM("ap_index", INT_MIN, INT_MAX, ap);
    if (null_out == BAD_ARGS) return BAD_ARGS;
    if (null_out == 0 || !arg(a, "wps_pin") || !strcmp(arg(a, "wps_pin"), "NULL"))
        return wifi_hal_setApWpsPin((INT)ap, NULL);
    if (arg(a, "wps_pin") == NULL || arg(a, "wps_pin")[0] == 0 ||
        strlen(arg(a, "wps_pin")) >= sizeof(pin)) return BAD_ARGS;
    copy_text(pin, sizeof(pin), arg(a, "wps_pin"));
    return wifi_hal_setApWpsPin((INT)ap, pin);
}

/* ------------------------------------------------------------------ */
/* Station mode                                                        */
/* ------------------------------------------------------------------ */

#include "onewifi_connect_structure.inc"

/* COMMAND wifi_hal_connect|ap_index ?bssid ?ssid ?freq ?output-pointer ?bss_field ?bss_value */
static INT call_wifi_hal_connect(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_BSS"};
    wifi_bss_info_t bss;
    long freq = 0;
    const char *ssid = arg(a, "ssid");
    int null_out = select_null_output(a, nulls, COUNT(nulls));
    (void)out; (void)cap;
    NUM("ap_index", INT_MIN, INT_MAX, ap);
    if (null_out == BAD_ARGS) return BAD_ARGS;
    OPT_NUM("freq", 0, INT_MAX, freq);
    memset(&bss, 0, sizeof(bss));
    if (arg(a, "bssid") != NULL && !parse_mac(arg(a, "bssid"), bss.bssid)) return BAD_ARGS;
    if (ssid != NULL) {
        if (ssid[0] == 0 || strlen(ssid) >= sizeof(ssid_t)) return BAD_ARGS;
        copy_text(bss.ssid, sizeof(ssid_t), ssid);
    }
    bss.freq = (UINT)freq;
    if (!connect_bss_override(a, &bss)) return BAD_ARGS;
    return wifi_hal_connect((INT)ap, null_out == 0 ? NULL : &bss);
}

/* COMMAND wifi_hal_disconnect|ap_index */
static INT call_wifi_hal_disconnect(const struct api_args *a, char *out, size_t cap)
{
    (void)out; (void)cap;
    NUM("ap_index", INT_MIN, INT_MAX, ap);
    return wifi_hal_disconnect((INT)ap);
}

/* COMMAND wifi_hal_staConnectionStatus_callback_register|?callback
 * callback ENABLE (default) installs the recorder. DISABLED or NULL, and any
 * unrecognized value, register a NULL callback (callback disabled).
 */
static INT call_wifi_hal_staConnectionStatus_callback_register(const struct api_args *a, char *out, size_t cap)
{
    const char *mode = arg(a, "callback");
    int enable = mode == NULL || !strcmp(mode, "ENABLE");
    if (enable) wifi_hal_staConnectionStatus_callback_register(on_sta_connection);
    else wifi_hal_staConnectionStatus_callback_register(NULL);
    if (enable) snprintf(out, cap, "callback: ENABLE\n");
    else if (!strcmp(mode, "DISABLED") || !strcmp(mode, "NULL")) snprintf(out, cap, "callback: NULL\n");
    else snprintf(out, cap, "callback: NULL (invalid value '%s' treated as NULL)\n", mode);
    return RETURN_OK;
}

/* ------------------------------------------------------------------ */
/* Data path                                                           */
/* ------------------------------------------------------------------ */

#define DATA_FRAME_CAPACITY 1024

/* COMMAND wifi_hal_sendDataFrame|ap_index mac data ?insert_llc ?eth_proto ?prio ?output-pointer
 * data is a hex string (optionally ':'-separated) of the payload bytes.
 */
static INT call_wifi_hal_sendDataFrame(const struct api_args *a, char *out, size_t cap)
{
    static const char *const nulls[] = {"NULL_DATA", "NULL_MAC"};
    unsigned char data[DATA_FRAME_CAPACITY];
    mac_address_t mac;
    int null_mac = arg(a, "mac") && !strcmp(arg(a, "mac"), "NULL");
    long insert_llc = 0, eth_proto = 0x0800, prio = wifi_data_priority_be;
    int null_out = select_null_output(a, nulls, COUNT(nulls));
    int len;
    (void)out; (void)cap;
    NUM("ap_index", INT_MIN, INT_MAX, ap);
    if (null_out == BAD_ARGS) return BAD_ARGS;
    if (!null_mac && null_out != 1 && !parse_mac(arg(a, "mac"), mac)) return BAD_ARGS;
    len = parse_hex_bytes(arg(a, "data"), data, sizeof(data));
    if (len <= 0) return BAD_ARGS;
    OPT_NUM("insert_llc", 0, 1, insert_llc);
    OPT_NUM("eth_proto", 0, 0xFFFF, eth_proto);
    OPT_NUM("prio", 0, INT_MAX, prio);
    return wifi_hal_sendDataFrame((INT)ap, null_mac || null_out == 1 ? NULL : mac,
                              null_out == 0 ? NULL : data, (UINT)len,
                              (BOOL)insert_llc, (UINT)eth_proto,
                              (wifi_data_priority_t)prio);
}

/* ------------------------------------------------------------------ */
/* Callback registration (option: ?callback = ENABLE | NULL)           */
/* ------------------------------------------------------------------ */

#define DEFINE_REGISTER_VOID(api, recorder)                                 \
    static INT call_##api(const struct api_args *a, char *out, size_t cap)  \
    { REGISTER_VOID(api, recorder); }

#define DEFINE_REGISTER_INT(api, recorder)                                  \
    static INT call_##api(const struct api_args *a, char *out, size_t cap)  \
    { REGISTER_INT(api, recorder); }

DEFINE_REGISTER_VOID(wifi_hal_newApAssociatedDevice_callback_register, on_associated)
DEFINE_REGISTER_VOID(wifi_hal_apDisassociatedDevice_callback_register, on_disassociated)
DEFINE_REGISTER_VOID(wifi_hal_apDeAuthEvent_callback_register, on_deauth)
DEFINE_REGISTER_VOID(wifi_hal_apStatusCode_callback_register, on_status_code)
DEFINE_REGISTER_VOID(wifi_hal_stamode_callback_register, on_stamode)
DEFINE_REGISTER_VOID(wifi_hal_ap_max_client_rejection_callback_register, on_max_client_rejection)
DEFINE_REGISTER_VOID(wifi_hal_radiusFallback_failover_callback_register, on_radius_fallback)
DEFINE_REGISTER_VOID(wifi_hal_radius_eap_failure_callback_register, on_radius_eap_failure)
DEFINE_REGISTER_VOID(wifi_hal_register_frame_hook, on_frame_hook)
DEFINE_REGISTER_INT(wifi_vapstatus_callback_register, on_vap_status)
DEFINE_REGISTER_INT(wifi_anqp_request_callback_register, on_anqp)
DEFINE_REGISTER_INT(wifi_chan_event_register, on_chan_event)

#include "onewifi_extended_apis.inc"

/* ------------------------------------------------------------------ */
/* Harness helpers (not HAL APIs)                                      */
/* ------------------------------------------------------------------ */

/* COMMAND onewifi_vl_get_callback_events| */
static INT call_onewifi_vl_get_callback_events(const struct api_args *a, char *out, size_t cap)
{
    (void)a;
    snprintf(out, cap,
             "associated: %lu\ndisassociated: %lu\ndeauth: %lu\nstatus_code: %lu\n"
             "stamode: %lu\nradius_fallback: %lu\nradius_eap_failure: %lu\n"
             "frame_hooks: %lu\nvap_status: %lu\n"
             "anqp: %lu\nchan_events: %lu\nscan_results: %lu\nsta_connection: %lu\n"
             "last_mac: %s\nlast_ap_index: %d\nlast_reason: %d\n",
             events.associated, events.disassociated, events.deauth,
             events.status_code, events.stamode, events.radius_fallback,
             events.radius_eap_failure, events.frame_hooks,
             events.vap_status, events.anqp, events.chan_events,
             events.scan_results, events.sta_connection,
             events.last_mac[0] ? events.last_mac : "none",
             events.last_ap_index, events.last_reason);
    {
        size_t used = strlen(out);
        if (!append_text(out, cap, &used,
                         "mgmt_frames: %lu\nmax_client_rejections: %lu\ncsi: %lu\nwps_events: %lu\n",
                         extended_mgmt_events, events.max_client_rejections,
                         extended_csi_events, extended_wps_events)) return RETURN_ERR;
    }
    return RETURN_OK;
}

/* COMMAND onewifi_vl_clear_callback_events| */
static INT call_onewifi_vl_clear_callback_events(const struct api_args *a, char *out, size_t cap)
{
    (void)a; (void)out; (void)cap;
    memset(&events, 0, sizeof(events));
    extended_mgmt_events = extended_csi_events = extended_wps_events = 0;
    return RETURN_OK;
}

/* ------------------------------------------------------------------ */
/* API table                                                           */
/* ------------------------------------------------------------------ */

/* Register adapters with required keys and ?optional keys. */
struct api_entry {
    const char *name;
    const char *options;
    INT (*call)(const struct api_args *, char *, size_t);
};
#define ENTRY(api, options) {#api, options, call_##api}
#define REG_ENTRY(api) {#api, "?callback", call_##api}
static const struct api_entry api_entries[] = {
    ENTRY(wifi_hal_pre_init, ""),
    ENTRY(wifi_hal_post_init, "radio_index ?vap-map ?output-pointer"),
    ENTRY(wifi_hal_add_station_bridge, "interface_name bridge_name"),
    ENTRY(wifi_getApManagementFramePowerControl, "ap_index ?output-pointer"),
    ENTRY(wifi_setApManagementFramePowerControl, "ap_index dbm"),
    ENTRY(wifi_getApAclDeviceNum, "ap_index ?output-pointer"),
    ENTRY(wifi_hal_getNeighboringWiFiStatus, "radio_index ?output-pointer"),
    REG_ENTRY(wifi_hal_mgmt_frame_callbacks_register),
    REG_ENTRY(wifi_hal_ap_max_client_rejection_callback_register),
    ENTRY(wifi_getRadioChannelStats, "radio_index chan_list ?output-pointer"),
    ENTRY(wifi_getApAssociatedDeviceDiagnosticResult3, "ap_index ?output-pointer"),
    ENTRY(wifi_getRadioTrafficStats2, "radio_index ?output-pointer"),
    ENTRY(wifi_sendActionFrameExt, "ap_index mac frequency wait frame ?len"),
    ENTRY(wifi_anqpSendResponse, "ap_index mac token id_type element_id data ?output-pointer"),
    ENTRY(wifi_setGASConfiguration,
          "advertisement_id pause response_timeout comeback_delay buffering_time response_limit ?output-pointer"),
    ENTRY(enablePassPointSettings,
          "ap_index passpoint_enable downstream_disable p2p_disable layer2_tif"),
    ENTRY(wifi_hal_set_neighbor_report, "ap_index add mac"),
    ENTRY(wifi_hal_send_mgmt_frame_response, "ap_index type status status_code frame mac rssi ?len ?output-pointer"),
    ENTRY(wifi_hal_startScan, "radio_index scan_mode dwell_time ?num ?chan_list ?output-pointer"),
    ENTRY(wifi_hal_set_acs_keep_out_chans, "radio_index band channel channel_width ?output-pointer ?operation_updates"),
    REG_ENTRY(wifi_csi_callback_register),
    ENTRY(wifi_hal_get_default_country_code, "?output-pointer"),
    ENTRY(wifi_hal_get_default_keypassphrase, "vap_index ?output-pointer"),
    ENTRY(wifi_hal_get_default_ssid, "vap_index ?output-pointer"),
    ENTRY(wifi_hal_get_default_radius_key, "vap_index ?output-pointer"),
    ENTRY(wifi_hal_get_default_wps_pin, "?output-pointer"),
    ENTRY(nvram_get_current_password, "vap_index ?output-pointer"),
    ENTRY(nvram_get_current_ssid, "vap_index ?output-pointer"),
    ENTRY(nvram_get_mgmt_frame_power_control, "vap_index ?output-pointer"),
    ENTRY(nvram_get_vap_enable_status, "vap_index ?output-pointer"),
    ENTRY(nvram_get_default_password, "vap_index ?output-pointer"),
    ENTRY(nvram_get_radio_enable_status, "radio_index ?output-pointer"),
    ENTRY(is_db_upgrade_required, "inactive_firmware"),
    ENTRY(wifi_hal_configNeighborReports, "ap_index enable auto_resp"),
    ENTRY(wifi_hal_setNeighborReports, "ap_index count ?macs ?channels ?info ?op_class ?phy ?report_field ?report_value"),
    ENTRY(wifi_hal_init, ""),
    ENTRY(wifi_hal_getHalCapability, "?output-pointer"),
    ENTRY(wifi_hal_getRadioTemperature, "radio_index ?output-pointer"),
    ENTRY(wifi_hal_getRadioTransmitPower, "radio_index ?output-pointer"),
    ENTRY(wifi_hal_get_RegDomain, "radio_index ?output-pointer"),
    REG_ENTRY(wifi_wpsEvent_callback_register),
    ENTRY(wifi_getRadioCaps, "radio_index"),
    ENTRY(wifi_getRadioOperatingParameters, "radio_index ?output-pointer"),
    ENTRY(wifi_hal_setRadioOperatingParameters,
          "radio_index enable band auto_channel channel channel_width variant "
          "country_code operating_class dtim_period beacon_interval transmit_power ?output-pointer"),
    ENTRY(wifi_hal_getScanResults, "radio_index ?channel ?band ?output-pointer"),
    ENTRY(wifi_hal_startNeighborScan, "ap_index scan_mode dwell_time ?chan_num ?chan_list ?output-pointer"),
    REG_ENTRY(wifi_hal_scanResults_callback_register),
    ENTRY(wifi_hal_getRadioVapInfoMap, "radio_index ?output-pointer"),
    ENTRY(wifi_hal_createVAP, "radio_index vap-map ?output-pointer"),
    ENTRY(wifi_hal_addApAclDevice, "ap_index mac"),
    ENTRY(wifi_hal_delApAclDevice, "ap_index mac"),
    ENTRY(wifi_hal_delApAclDevices, "ap_index"),
    ENTRY(wifi_hal_setApMacAddressControlMode, "ap_index mode"),
    ENTRY(wifi_hal_kickAssociatedDevice, "ap_index mac"),
    ENTRY(wifi_hal_setApWpsButtonPush, "ap_index"),
    ENTRY(wifi_hal_setApWpsCancel, "ap_index"),
    ENTRY(wifi_hal_setApWpsPin, "ap_index wps_pin ?output-pointer"),
    ENTRY(wifi_hal_connect, "ap_index ?bssid ?ssid ?freq ?output-pointer ?bss_field ?bss_value"),
    ENTRY(wifi_hal_disconnect, "ap_index"),
    REG_ENTRY(wifi_hal_staConnectionStatus_callback_register),
    ENTRY(wifi_hal_sendDataFrame, "ap_index mac data ?insert_llc ?eth_proto ?prio ?output-pointer"),
    REG_ENTRY(wifi_hal_newApAssociatedDevice_callback_register),
    REG_ENTRY(wifi_hal_apDisassociatedDevice_callback_register),
    REG_ENTRY(wifi_hal_apDeAuthEvent_callback_register),
    REG_ENTRY(wifi_hal_apStatusCode_callback_register),
    REG_ENTRY(wifi_hal_stamode_callback_register),
    REG_ENTRY(wifi_hal_radiusFallback_failover_callback_register),
    REG_ENTRY(wifi_hal_radius_eap_failure_callback_register),
    REG_ENTRY(wifi_hal_register_frame_hook),
    REG_ENTRY(wifi_vapstatus_callback_register),
    REG_ENTRY(wifi_anqp_request_callback_register),
    REG_ENTRY(wifi_chan_event_register),
    ENTRY(onewifi_vl_get_callback_events, ""),
    ENTRY(onewifi_vl_clear_callback_events, ""),
};

/* Validate required and optional fields independently of their argv order. */
static int valid_options(const struct api_entry *entry, const struct api_args *a)
{
    const char *cursor = entry->options;
    size_t matched = 0;
    while (*cursor) {
        const char *key;
        size_t length, i;
        int optional = *cursor == '?';
        int found = 0;
        if (optional) ++cursor;
        key = cursor;
        while (*cursor && *cursor != ' ') ++cursor;
        length = (size_t)(cursor - key);
        for (i = 0; i < a->count; ++i) {
            if (strlen(a->key[i]) == length && !strncmp(a->key[i], key, length)) {
                found = 1; ++matched; break;
            }
        }
        if (!optional && !found) return 0;
        while (*cursor == ' ') ++cursor;
    }
    return matched == a->count;
}

static int format_api_result(INT rc, const char *result,
                                              char *response, size_t cap)
{
    size_t used = 0;
    if (rc == BAD_ARGS) {
        if (!strncmp(result, "error:", 6)) {
            snprintf(response, cap, "status: -1\n%s", result);
            return VL_INVALID_REQUEST;
        }
        return invalid_request(response, cap, "invalid argument value");
    }
    if (rc == HAL_UNAVAILABLE) {
        snprintf(response, cap, "status: -1\nerror: HAL symbol unavailable in linked provider\n");
        return VL_HAL_ERROR;
    }
    /* Non-zero HAL codes (such as -1) are reported verbatim in "status:". */
    if (!append_text(response, cap, &used, "status: %d\n", rc) ||
        (rc == RETURN_OK && !append_text(response, cap, &used, "%s", result)) ||
        (rc != RETURN_OK && !append_text(response, cap, &used, "%s",
            !strncmp(result, "error:", 6) ? result : "error: HAL operation failed\n"))) {
        snprintf(response, cap, "status: -1\nerror: response too large\n");
        return VL_HAL_ERROR;
    }
    return rc == RETURN_OK ? VL_OK : VL_HAL_ERROR;
}

/* The frame owns this mutable command buffer for the duration of dispatch. */
int onewifihal_dispatch_command(char *command, char *response, size_t cap)
{
    struct api_args args = {0};
    const char *name = NULL;
    char *save = NULL, *token;
    const struct api_entry *entry = NULL;
    size_t i, used = 0;
    INT rc;
    char result[VL_MAX_PAYLOAD] = {0};
    if (!response || cap == 0) return VL_INVALID_REQUEST;
    if (!command) return invalid_request(response, cap, "missing command");
    token = strtok_r(command, " \t\r\n", &save);
    while (token) {
        char *key;
        char *value;
        char *equals;

        if (strcmp(token, "--list-apis") == 0) {
            if (name)
                return invalid_request(response, cap, "multiple commands");
            name = "list";
        } else {
            /* All HAL APIs use the same --onewifi-api selector. */
            if (strncmp(token, "--", 2) != 0 || !token[2])
                return invalid_request(response, cap,
                                       "expected --key=value or --key value");

            key = token + 2;
            equals = strchr(key, '=');
            if (equals) {
                *equals = 0;
                value = equals + 1;
            } else {
                value = strtok_r(NULL, " \t\r\n", &save);
            }

            if (!value || !*value || strncmp(value, "--", 2) == 0)
                return invalid_request(response, cap, "missing option value");

            if (strcmp(key, "onewifi-api") == 0) {
                if (name)
                    return invalid_request(response, cap, "multiple commands");
                name = value;
            } else {
                if (!*key || args.count == ARG_COUNT || has_key(&args, key))
                    return invalid_request(response, cap,
                                           "duplicate or excessive options");
                args.key[args.count] = key;
                args.value[args.count] = value;
                ++args.count;
            }
        }
        token = strtok_r(NULL, " \t\r\n", &save);
    }
    if (!name)
        return invalid_request(response, cap, "missing API selector");
    if (!strcmp(name, "list")) {
        if (args.count) return invalid_request(response, cap, "list takes no arguments");
        if (!append_text(response, cap, &used, "status: 0\n")) return VL_HAL_ERROR;
        for (i = 0; i < COUNT(api_entries); ++i)
            if (!append_text(response, cap, &used, "api: %s options: %s\n",
                             api_entries[i].name, api_entries[i].options)) {
                snprintf(response, cap, "status: -1\nerror: response too large\n");
                return VL_HAL_ERROR;
            }
        return VL_OK;
    }

    for (i = 0; i < COUNT(api_entries); ++i)
        if (!strcmp(name, api_entries[i].name)) { entry = &api_entries[i]; break; }
    if (!entry) return invalid_request(response, cap, "unknown or disabled API; use --list-apis");
    if (!valid_options(entry, &args))
        return invalid_request(response, cap,
            "missing required or unknown API options; use --list-apis");
    fprintf(stderr, "ONEWIFI_API_BEGIN api=%s route=command\n", entry->name);
    fflush(stderr);
    rc = entry->call(&args, result, sizeof(result));
    fprintf(stderr, "ONEWIFI_API_END api=%s status=%d\n", entry->name, (int)rc);
    return format_api_result(rc, result, response, cap);
}

/*
 * Deliberately narrow JSON schema: API-specific literal keys with integer,
 * string, or null (string fields only) values. No nested objects, booleans,
 * arrays, or extra fields, and strings carry no escapes or control characters.
 * Parse the entire document before invoking any HAL operation.
 */
struct json_field { const char *key; char type; /* 'i' integer, 's' string|null */ };

static char *json_space(char *cursor)
{
    return cursor + strspn(cursor, " \t\r\n");
}

static int parse_json_fields(char *json, struct api_args *args,
                      const struct json_field *fields, size_t count, int optional)
{
    char *cursor = json_space(json);
    size_t i;
    if (!count || count > ARG_COUNT || *cursor != '{') return 0;
    ++cursor;
    for (i = 0; i < count; ++i) {
        char *key, *end, *value = NULL, *terminate = NULL;
        size_t k;
        int separator;
        cursor = json_space(cursor);
        if (*cursor != '"') return 0;
        key = ++cursor;
        end = strchr(cursor, '"');
        if (!end) return 0;
        *end = 0;
        cursor = json_space(end + 1);
        for (k = 0; k < count; ++k)
            if (!strcmp(key, fields[k].key)) break;
        if (k == count || has_key(args, fields[k].key)) return 0;
        if (*cursor != ':') return 0;
        cursor = json_space(cursor + 1);
        if (fields[k].type == 's') {
            if (!strncmp(cursor, "null", 4)) {
                cursor += 4; /* value stays NULL: a real NULL pointer for the HAL */
            } else {
                char *p;
                if (*cursor != '"') return 0;
                value = ++cursor;
                end = strchr(cursor, '"');
                if (!end) return 0;
                for (p = value; p < end; ++p)
                    if (*p == '\\' || (unsigned char)*p < 0x20) return 0;
                *end = 0;
                cursor = end + 1;
            }
        } else {
            value = cursor;
            if (*cursor == '-') ++cursor;
            if (*cursor < '0' || *cursor > '9') return 0;
            /* JSON forbids leading zeroes; values such as 01 fail at delimiter. */
            if (*cursor == '0') ++cursor;
            else while (*cursor >= '0' && *cursor <= '9') ++cursor;
            terminate = cursor;
        }
        cursor = json_space(cursor);
        separator = *cursor;
        if (separator != '}' && separator != ',') return 0;
        if (!optional && separator != (i + 1 == count ? '}' : ',')) return 0;
        if (terminate) {
            /* Normalize JSON negative zero before existing numeric validation. */
            if (value[0] == '-' && value[1] == '0' && terminate - value == 2) ++value;
            *terminate = 0;
        }
        args->key[args->count] = fields[k].key;
        args->value[args->count++] = value;
        ++cursor;
        if (separator == '}') return *json_space(cursor) == 0;
    }
    return 0;
}

static int parse_json(char *json, struct api_args *args,
                      const struct json_field *fields, size_t count)
{
    return parse_json_fields(json, args, fields, count, 0);
}

struct json_api {
    const char *name;
    const struct json_field *fields;
    size_t count;
    INT (*call)(const struct api_args *, char *, size_t);
    const char *error;
};
static const struct json_field acl_mac_fields[] = {{"ap_index", 'i'}, {"mac", 's'}};
static const struct json_field mac_mode_fields[] = {{"ap_index", 'i'}, {"mode", 'i'}};
static const struct json_field wps_pin_fields[] = {{"ap_index", 'i'}, {"wps_pin", 's'}};
static const struct json_field ap_only_fields[] = {{"ap_index", 'i'}};
/* All fields required; empty passphrase is explicit for open/OWE.
 * JSON is used so SSIDs and credentials can contain spaces. The existing
 * bounded parser deliberately rejects escapes, null credentials and extras.
 */
static const struct json_field create_ap_fields[] = {
    {"radio_index", 'i'}, {"vap-map", 's'}, {"ssid", 's'}, {"enabled", 'i'},
    {"showSsid", 'i'}, {"isolation", 'i'}, {"bssMaxSta", 'i'},
    {"wmm_enabled", 'i'}, {"UAPSDEnabled", 'i'},
    {"mac_filter_enable", 'i'}, {"mac_filter_mode", 'i'},
    {"security_mode", 'i'}, {"encr", 'i'}, {"mfp", 'i'},
    {"key_type", 'i'}, {"passphrase", 's'},
    {"mgmtPowerControl", 'i'}, {"bssTransitionActivated", 'i'},
    {"nbrReportActivated", 'i'}, {"wmmNoAck", 'i'}, {"bssHotspot", 'i'},
    {"wpsPushButton", 'i'}, {"network_initiated_greylist", 'i'},
    {"mcast2ucast", 'i'}, {"connected_building_enabled", 'i'},
    {"mdu_enabled", 'i'}, {"mbo_enabled", 'i'},
    {"wpa3_transition_disable", 'i'}, {"rekey_interval", 'i'},
    {"strict_rekey", 'i'}, {"eapol_key_timeout", 'i'}, {"eapol_key_retries", 'i'},
    {"eap_identity_req_timeout", 'i'}, {"eap_identity_req_retries", 'i'},
    {"eap_req_timeout", 'i'}, {"eap_req_retries", 'i'},
    {"disable_pmksa_caching", 'i'},
    {"rapidReconnectEnable", 'i'}, {"rapidReconnThreshold", 'i'},
    {"vapStatsEnable", 'i'}, {"sec_changed", 'i'}, {"beaconRate", 'i'},
    {"wepKeyLength", 'i'}, {"hostap_mgt_frame_ctrl", 'i'},
    {"interop_ctrl", 'i'}, {"interop_tel", 'i'}, {"inum_sta", 'i'},
    {"intf_offload_type", 'i'},
    {"amenities_speed_tier", 'i'},
    {"repurposed_vap_name", 's'}, {"repurposed_bridge_name", 's'},
    {"beaconRateCtl", 's'}, {"interop_info", 's'},
    {"multi_ap_backhaul_ssid", 's'}, {"multi_ap_backhaul_network_key", 's'},
    {"wps_enable", 'i'}, {"wps_methods", 'i'}, {"wps_pin", 's'},
    {"vendor_elements_hex", 's'}, {"vendor_elements_len", 'i'}
};

/* Enumerate the schema, not raw JSON: never echo unknown fields or secrets.
 * Omitted optional settings are inherited, not silently defaulted to zero.
 */
static void append_ap_inputs(const struct api_args *args, char *out, size_t cap)
{
    size_t i, used = strlen(out);
    for (i = 0; i < COUNT(create_ap_fields); ++i) {
        const char *name = create_ap_fields[i].key;
        const char *value = arg(args, name);
        if (!value) {
            if (!append_text(out, cap, &used, "input.%s=%s\n", name,
                             i < 16 ? "<missing>" : "<provider-baseline>")) return;
        } else if (create_ap_fields[i].type == 's' && strcmp(name, "vap-map")) {
            if (!append_text(out, cap, &used, "input.%s=<redacted> length=%u\n",
                             name, (unsigned)strlen(value))) return;
        } else {
            if (!append_text(out, cap, &used, "input.%s=%.160s\n", name, value)) return;
        }
    }
}

#define JSON_MAC_ERR "expected JSON integer field ap_index and string-or-null field mac"
#define JSON_AP_ERR "expected JSON integer field ap_index"
#define JSON_ENTRY(api, fields, err) {#api, fields, COUNT(fields), call_##api, err}
static const struct json_api json_apis[] = {
    JSON_ENTRY(wifi_hal_addApAclDevice, acl_mac_fields, JSON_MAC_ERR),
    JSON_ENTRY(wifi_hal_delApAclDevice, acl_mac_fields, JSON_MAC_ERR),
    JSON_ENTRY(wifi_hal_kickAssociatedDevice, acl_mac_fields, JSON_MAC_ERR),
    JSON_ENTRY(wifi_hal_delApAclDevices, ap_only_fields, JSON_AP_ERR),
    JSON_ENTRY(wifi_hal_setApMacAddressControlMode, mac_mode_fields,
               "expected JSON integer fields ap_index, mode"),
    JSON_ENTRY(wifi_hal_setApWpsButtonPush, ap_only_fields, JSON_AP_ERR),
    JSON_ENTRY(wifi_hal_setApWpsCancel, ap_only_fields, JSON_AP_ERR),
    JSON_ENTRY(wifi_hal_setApWpsPin, wps_pin_fields,
               "expected JSON integer field ap_index and string-or-null field wps_pin"),
    JSON_ENTRY(wifi_hal_disconnect, ap_only_fields, JSON_AP_ERR),
};

/* PUBLIC_INTERFACE */
int onewifihal_dispatch_json(char *request, char *response, size_t cap)
{
    struct api_args args = {0};
    char result[VL_MAX_PAYLOAD] = {0};
    char *json;
    size_t i;
    INT rc;
    if (!response || cap == 0) return VL_INVALID_REQUEST;
    if (!request || !(json = strchr(request, '\n')))
        return invalid_request(response, cap, "missing JSON API envelope");
    *json++ = 0;
    if (!strcmp(request, "wifi_hal_createVAP") ||
        !strcmp(request, "wifi_hal_post_init")) {
        if (!parse_json_fields(json, &args, create_ap_fields, COUNT(create_ap_fields), 1))
            return invalid_request(response, cap,
                "stage=json_parse expected complete AP JSON fields; check types, duplicates, unknown fields and unsupported escapes");
        for (i = 0; i < 16; ++i)
            if (!has_key(&args, create_ap_fields[i].key)) {
                snprintf(result, sizeof(result),
                         "error: stage=required_inputs missing required AP JSON field=%s\n",
                         create_ap_fields[i].key);
                append_ap_inputs(&args, result, sizeof(result));
                return format_api_result(BAD_ARGS, result, response, cap);
            }
        fprintf(stderr, "ONEWIFI_API_BEGIN api=%s route=json\n", request);
        fflush(stderr);
        rc = call_configure_ap(&args, result, sizeof(result),
                               !strcmp(request, "wifi_hal_post_init"));
        fprintf(stderr, "ONEWIFI_API_END api=%s status=%d\n", request, (int)rc);
        append_ap_inputs(&args, result, sizeof(result));
        return format_api_result(rc, result, response, cap);
    }
    for (i = 0; i < COUNT(json_apis); ++i) {
        const struct json_api *api = &json_apis[i];
        if (strcmp(request, api->name)) continue;
        if (!parse_json(json, &args, api->fields, api->count))
            return invalid_request(response, cap, api->error);
        fprintf(stderr, "ONEWIFI_API_BEGIN api=%s route=json\n", api->name);
        fflush(stderr);
        rc = api->call(&args, result, sizeof(result));
        fprintf(stderr, "ONEWIFI_API_END api=%s status=%d\n", api->name, (int)rc);
        return format_api_result(rc, result, response, cap);
    }
    return invalid_request(response, cap,
        "JSON is supported only for APIs that take input fields; use --list-apis");
}
