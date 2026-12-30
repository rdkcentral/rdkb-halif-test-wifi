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

#define _POSIX_C_SOURCE 200809L
#include "vl_generic.h"
#include "../dispatcher/include/vl_common.h"
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "onewifi_profile.h"

static void usage(const char *program)
{
    printf("Usage: %s --component=NAME [--socket=PATH] "
           "[--timeout=SECONDS] "
           "(--api=NAME [--FIELD=VALUE ...] [--json=JSON] | --list-apis)\n"
           "--timeout: integer seconds 1-300 for each transport phase.\n"
           "Default: 55 seconds for wifi_hal_post_init/wifi_hal_createVAP; 10 otherwise.\n"
           "Component: %s\n"
           "Socket: --socket, then %s, then %s.\n"
           "Magic and API selector are resolved from the component.\n"
           "Post-init: --vap-map=validN|invalidN --profile=PATH reads radio and VAP entries from JSON.\n"
           "Literal --vap-map=index:mode:name:bridge,... remains supported.\n"
           "Full AP input: --api=wifi_hal_createVAP|wifi_hal_post_init --json='OBJECT' (do not mix named fields).\n"
           "Optional JSON keys include mgmtPowerControl and rekey_interval.\n"
           "Additional AP keys: rapidReconnectEnable, rapidReconnThreshold, vapStatsEnable,\n"
           "sec_changed, beaconRate (one numeric WIFI_BITRATE value), wepKeyLength,\n"
           "hostap_mgt_frame_ctrl, interop_ctrl, interop_tel, inum_sta, intf_offload_type,\n"
           "repurposed_vap_name, repurposed_bridge_name, beaconRateCtl, interop_info,\n"
           "multi_ap_backhaul_ssid, multi_ap_backhaul_network_key,\n"
           "wps_enable, wps_methods (numeric mask), wps_pin (empty, 4 digits, or valid 8-digit PIN),\n"
           "vendor_elements_hex (complete DD IEs; empty clears), vendor_elements_len (must match bytes).\n"
           "Omitted optional fields retain provider values; strings are bounded, not truncated.\n"
           "Nested AP/STA structures, symbolic enums and getter-only BSSID overrides are not accepted.\n"
           "Required JSON keys: radio_index, vap-map, ssid, enabled, showSsid, isolation,\n"
           "bssMaxSta, wmm_enabled, UAPSDEnabled, mac_filter_enable, mac_filter_mode,\n"
           "security_mode, encr, mfp, key_type, passphrase. Booleans use integer 0/1.\n"
           "vap-map selects exactly one existing AP; index/name/bridge/radio must match provider readback.\n"
           "Security mode/encr/MFP/key type use HAL enum numbers. Open/OWE require an empty passphrase.\n"
           "Unexposed nested AP settings are preserved from provider readback; malformed maps are refused.\n"
           "Exit: 0 success, 1 HAL/transport failure, 2 invalid request.\n",
           program, vl_component_config.name, vl_component_config.socket_env,
           vl_component_config.default_socket);
}

static int token(const char *s)
{
    return *s && !strpbrk(s, " \t\r\n");
}

static int append(unsigned char *request, size_t *used, const char *s)
{
    size_t length = strlen(s);
    if (!token(s) || *used + length + 2 > VL_MAX_PAYLOAD)
        return -1;
    if (*used > 1)
        request[(*used)++] = ' ';
    memcpy(request + *used, s, length + 1);
    *used += length;
    return 0;
}



/* PUBLIC_INTERFACE */
/** Forward one request using explicit endpoint, protocol and server selector. */
int main(int argc, char **argv)
{
    const char *path = NULL, *component_name = NULL, *selector = NULL;
    const char *api_name = NULL, *json = NULL;
    const char *timeout_arg = NULL;
    const char *profile = NULL, *vap_map = NULL, *radio_index = NULL;
    char resolved_map[VL_MAX_PAYLOAD], resolved_radio[32];
    char resolved_json[VL_MAX_PAYLOAD];
    char map_option[VL_MAX_PAYLOAD], radio_option[64];
    const vl_component *route = &vl_component_config;
    struct { const char *name; const char **value; } options[] = {
        {"--socket", &path},
        {"--component", &component_name},
        {"--api", &api_name},
        {"--json", &json},
        {"--profile", &profile},
        {"--vap-map", &vap_map},
        {"--radio_index", &radio_index},
        {"--timeout", &timeout_arg}
    };
    unsigned char request[VL_MAX_PAYLOAD] = {VL_REQ_HAL, 0};
    unsigned char response[VL_MAX_PAYLOAD];
    size_t used = 1, j;
    uint32_t size, magic;

    int i, fd, listing = 0, fields = 0;
    for (i = 1; i < argc; ++i) {
        if (!strcmp(argv[i], "--help")) {
            usage(argv[0]);
            return 0;
        }
        for (j = 0; j < sizeof(options) / sizeof(options[0]); ++j) {
            size_t n = strlen(options[j].name);
            const char *value;
            if (strncmp(argv[i], options[j].name, n) ||
                (argv[i][n] && argv[i][n] != '='))
                continue;
            if (*options[j].value) {
                fprintf(stderr, "Duplicate routing/API/JSON option\n");
                return 2;
            }
            if (argv[i][n] == '=')
                value = argv[i] + n + 1;
            else if (++i < argc)
                value = argv[i];
            else {
                fprintf(stderr, "Option requires a value\n");
                return 2;
            }
            if (options[j].value != &json &&
                (!*value || !strncmp(value, "--", 2))) {
                fprintf(stderr, "Option requires a nonempty value\n");
                return 2;
            }
            *options[j].value = value;
            break;
        }
        if (j < sizeof(options) / sizeof(options[0]))
            continue;
        if (!strcmp(argv[i], "--magic") ||
            !strncmp(argv[i], "--magic=", sizeof("--magic=") - 1) ||
            !strcmp(argv[i], "--api-option") ||
            !strncmp(argv[i], "--api-option=", sizeof("--api-option=") - 1)) {
            fprintf(stderr,
                    "Use --component; --magic and --api-option are no longer supported\n");
            return 2;
        }
        if (!strcmp(argv[i], "--list-apis")) {
            if (listing++) {
                fprintf(stderr, "Duplicate --list-apis\n");
                return 2;
            }
            continue;
        }
        if (append(request, &used, argv[i]) < 0) {
            fprintf(stderr, "Command arguments must be nonempty tokens without whitespace and fit the request\n");
            return 2;
        }
        fields = 1;
    }
    if (timeout_arg) {
        char *end;
        long seconds;
        errno = 0;
        seconds = strtol(timeout_arg, &end, 10);
        if (errno || end == timeout_arg || *end ||
            strspn(timeout_arg, "0123456789") != strlen(timeout_arg) ||
            seconds < 1 || seconds > 300 ||
            vl_set_timeout_ms((int)(seconds * 1000)) < 0) {
            fprintf(stderr, "--timeout must be an integer number of seconds from 1 to 300\n");
            return 2;
        }
    }
    if (vap_map && profile_selector(vap_map) != 0) {
        if (profile_selector(vap_map) < 0 || !profile || !api_name ||
            strcmp(api_name, "wifi_hal_post_init") || json || listing) {
            fprintf(stderr, "Use --api=wifi_hal_post_init --vap-map=validN|invalidN --profile=PATH\n");
            return 2;
        }
        if (!profile_map(profile, vap_map, resolved_radio, sizeof(resolved_radio),
                         resolved_map, sizeof(resolved_map),
                         resolved_json, sizeof(resolved_json))) return 2;
        if (radio_index && strcmp(radio_index, resolved_radio)) {
            fprintf(stderr, "--radio_index conflicts with the selected JSON case\n");
            return 2;
        }
        if (*resolved_json) {
            json = resolved_json;
            radio_index = NULL;
            vap_map = NULL;
        } else {
            radio_index = resolved_radio;
            vap_map = resolved_map;
        }
    } else if (profile) {
        fprintf(stderr, "--profile requires --vap-map=validN|invalidN\n");
        return 2;
    }
    if (radio_index) {
        int n = snprintf(radio_option, sizeof(radio_option), "--radio_index=%s", radio_index);
        if (n < 0 || (size_t)n >= sizeof(radio_option) ||
            append(request, &used, radio_option) < 0) return 2;
        fields = 1;
    }
    if (vap_map) {
        int n = snprintf(map_option, sizeof(map_option), "--vap-map=%s", vap_map);
        if (n < 0 || (size_t)n >= sizeof(map_option) ||
            append(request, &used, map_option) < 0) return 2;
        fields = 1;
    }
    if (!component_name ||
        (listing ? (api_name || json || fields) : !api_name) ||
        (api_name && !token(api_name)) || (json && fields)) {
        usage(argv[0]);
        return 2;
    }

    if (strcmp(component_name, route->name)) {
        fprintf(stderr, "Unknown component: %s\n", component_name);
        return 2;
    }

    /* AP configuration can outlast the generic ten-second exchange budget.
     * Match the host runner; never replay a possibly completed mutation. */
    if (!timeout_arg && api_name &&
        (!strcmp(api_name, "wifi_hal_post_init") ||
         !strcmp(api_name, "wifi_hal_createVAP"))) {
        if (vl_set_timeout_ms(55000) < 0) {
            perror("Set AP configuration timeout");
            return 1;
        }
    }

    if (!path || !*path)
        path = getenv(route->socket_env);
    if (!path || !*path)
        path = route->default_socket;

    magic = route->magic;
    selector = route->api_option;
    if (fields) {
        const char *cursor = (const char *)request + 1;
        size_t n = strlen(selector);
        while (*cursor) {
            if (!strncmp(cursor, selector, n) &&
                (!cursor[n] || cursor[n] == '=' || cursor[n] == ' ')) {
                fprintf(stderr, "Use --api, not the wire API selector\n");
                return 2;
            }
            cursor = strchr(cursor, ' ');
            if (!cursor)
                break;
            ++cursor;
        }
    }
    if (json) {
        int length = snprintf((char *)request + 1, sizeof(request) - 1,
                              "%s\n%s", api_name, json);
        if (length < 0 || (size_t)length >= sizeof(request) - 1) {
            fprintf(stderr, "JSON request too large\n");
            return 2;
        }
        request[0] = VL_REQ_HAL_JSON;
        used = (size_t)length + 1;
    } else if (listing) {
        if (append(request, &used, "--list-apis") < 0)
            return 2;
    } else if (append(request, &used, selector) < 0 ||
               append(request, &used, api_name) < 0) {
        fprintf(stderr, "Request too large\n");
        return 2;
    }
    fd = vl_connect(path);
    if (fd < 0) {
        perror("Connect to VL");
        return 1;
    }
    if (vl_send_frame(fd, magic, VL_MSG_REQUEST, request,
                              (uint32_t)used + 1) < 0 ||
        vl_recv_frame(fd, magic, VL_MSG_RESPONSE, response,
                              sizeof(response), &size) < 0) {
        perror("VL exchange");
        close(fd);
        return 1;
    }
    close(fd);
    if (size < 2 || response[size - 1] != '\0' ||
        memchr(response + 1, '\0', size - 2) ||
        response[0] > VL_HAL_ERROR) {
        fprintf(stderr, "Invalid server response\n");
        return 1;
    }
    /* Display response, excluding the wire status byte and terminating NUL. */
    printf("Response received (%u bytes)\n", (unsigned int)size);
    if (size > 2) {
        printf("\n=== RESPONSE ===\n");
        fwrite(response + 1, 1, size - 2, stdout);
        printf("\n=== END ===\n\n");
    }
    if (response[0] == VL_INVALID_REQUEST)
        return 2;
    return response[0] == VL_OK ? 0 : 1;
}
