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

#ifndef ONEWIFI_VL_COMMON_H
#define ONEWIFI_VL_COMMON_H

#include <stdint.h>

#define ONEWIFI_VL_MAGIC UINT32_C(0x57564c31) /* "WVL1": OneWiFi VL, protocol version 1 */
#define ONEWIFI_VL_MAX_PAYLOAD 8192U
#define ONEWIFI_VL_TIMEOUT_MS 10000
/* Used when ONEWIFI_VL_SOCKET_PATH is unset/empty and --socket is omitted. */
#define ONEWIFI_VL_DEFAULT_SOCKET_PATH "/tmp/onewifi_vl-run.sock"
#define ONEWIFI_VL_SOCKET_ENV "ONEWIFI_VL_SOCKET_PATH"

/*
 * Wire header: three network-byte-order uint32_t words: magic, type, size.
 * ACK: the same header with type=ACK and size=0.
 * Request payload: HAL request byte (1), followed by a NUL-terminated
 * command string: "--onewifi-api=NAME [--FIELD=VALUE ...]" or "--list-apis".
 * NAME is the onewifi-hal-adapter function name, e.g. wifi_hal_getHalCapability
 * or wifi_hal_createVAP. Use --list-apis for the per-API option
 * names. Value-bearing options also accept "--key value". Tokens must not
 * contain whitespace; socket selection is CLI-local and never part of the
 * payload. --output-pointer=NULL makes the server pass a real local NULL
 * for an out parameter; no pointer or struct ever crosses the wire.
 * JSON request payload: request byte (2), API name, newline, and a
 * NUL-terminated JSON object (inline document, not a path).
 * API selection, argument validation, and HAL calls belong to the server.
 * Response payload: status byte, followed by NUL-terminated "name: value"
 * result text (status first; "error: HAL operation failed" on HAL failure).
 * Exchange: request header, ACK, request payload, response header, ACK,
 * response payload. One request per connection. No pointers/structs on wire.
 */
#endif
