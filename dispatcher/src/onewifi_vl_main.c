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

#define _DEFAULT_SOURCE
#define _POSIX_C_SOURCE 200809L
#include "vl_generic.h"

#ifdef VL_SERVER
#include "onewifihal_apis.h"
static int command(char *s, char *r, size_t n) { return onewifihal_dispatch_command(s,r,n); }
static int json(char *s, char *r, size_t n) { return onewifihal_dispatch_json(s,r,n); }
#define COMMAND command
#define JSON json
#else
#define COMMAND NULL
#define JSON NULL
#endif
const vl_component vl_component_config = {
    "onewifi", "--onewifi-api", "ONEWIFI_VL_SOCKET_PATH", "/tmp/onewifi_vl-run.sock",
    UINT32_C(0x57564c31), "status: -1\nerror: invalid HAL request payload\n",
    COMMAND, JSON
};

#ifdef VL_SERVER
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "wifi_hal.h"
#include "wifi_hal_rdk_framework.h"

static volatile sig_atomic_t stopped;

static void stop_server(int signal_number)
{
    (void)signal_number;
    stopped = 1;
}

static void fatal_server(int signal_number)
{
    /* SA_RESETHAND restores the default disposition before this handler runs.
     * No stdio, allocation, recovery or HAL calls are safe in this context. */
    switch (signal_number) {
    case SIGSEGV:
        (void)write(STDERR_FILENO, "ONEWIFI_FATAL signal=SIGSEGV\n",
                    sizeof("ONEWIFI_FATAL signal=SIGSEGV\n") - 1);
        break;
    case SIGBUS:
        (void)write(STDERR_FILENO, "ONEWIFI_FATAL signal=SIGBUS\n",
                    sizeof("ONEWIFI_FATAL signal=SIGBUS\n") - 1);
        break;
    case SIGABRT:
        (void)write(STDERR_FILENO, "ONEWIFI_FATAL signal=SIGABRT\n",
                    sizeof("ONEWIFI_FATAL signal=SIGABRT\n") - 1);
        break;
    }
    /* The signal is blocked until this handler returns, then terminates using
     * its default action (including a core dump if enabled by the system). */
    (void)raise(signal_number);
}

/* PUBLIC_INTERFACE */
/**
 * Start the configured component VL server using optional --socket=PATH, then
 * its nonempty socket environment override, then its configured default path.
 * Return zero on graceful shutdown, nonzero on configuration/transport failure.
 */
int main(int argc, char **argv)
{
    /* Read the socket environment override configured by the component. */
    const char *path = getenv(vl_component_config.socket_env);
    struct sigaction action;
    int fd, rc, i;
    /* Resolve the fallback before parsing so explicit values retain priority. */
    if (!path || !*path)
        path = VL_DEFAULT_SOCKET_PATH;
    for (i = 1; i < argc; ++i) {
        if (strcmp(argv[i], "--help") == 0) {
            printf("Usage: %s [--socket=PATH]\nSocket environment: %s; default: %s\n", argv[0], vl_component_config.socket_env, VL_DEFAULT_SOCKET_PATH);
            return 0;
        }
        if (strncmp(argv[i], "--socket=", 9) != 0) {
            fprintf(stderr, "Unknown option: %s\n", argv[i]);
            return 2;
        }
        path = argv[i] + 9;
    }
    if (!path || !*path) {
        fprintf(stderr, "Provide a nonempty --socket=PATH or component socket environment value\n");
        return 2;
    }
    memset(&action, 0, sizeof(action));
    action.sa_handler = stop_server;
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGINT, &action, NULL) < 0 ||
        sigaction(SIGTERM, &action, NULL) < 0) {
        perror("sigaction");
        return 1;
    }
    action.sa_handler = fatal_server;
    action.sa_flags = SA_RESETHAND;
    if (sigaction(SIGSEGV, &action, NULL) < 0 ||
        sigaction(SIGBUS, &action, NULL) < 0 ||
        sigaction(SIGABRT, &action, NULL) < 0) {
        perror("fatal sigaction");
        return 1;
    }
    /* Adapter globals belong to this process, not the OneWiFi service. */
    rc = wifi_hal_pre_init();
    if (rc != RETURN_OK) {
        fprintf(stderr, "OneWiFi adapter pre-initialization failed: %d\n", rc);
        return 1;
    }
    fd = vl_create_server(path);
    if (fd < 0) {
        perror("Create server socket (existing paths are not overwritten)");
        return 1;
    }
    fprintf(stderr, "%s VL server on %s\n",vl_component_config.name, path);
    rc = vl_server_loop(fd, &stopped);
    if (rc < 0)
        fprintf(stderr, "Server failed: %s\n", strerror(errno));
    close(fd);
    unlink(path);
    return rc < 0 ? 1 : 0;
}
#endif /* VL_SERVER */
