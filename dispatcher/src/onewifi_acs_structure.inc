/* ACS updates are applied to a complete provider readback, never raw ABI bytes.
 * Grammar: vendor.member[index]=decimal;other.member=decimal
 * radarDetected uses hex bytes (empty is allowed); embedded NUL is forbidden.
 * Each request is independent. Limits bound parser work and IPC payload use.
 * Storage/count bounds only: regulatory and cross-field acceptance is HAL-owned.
 */
#define ACS_UPDATES_MAX 64
#define ACS_UPDATES_BYTES 7000

static int acs_member_update(wifi_radio_operationParam_t *p,
                             const char *path, const char *text)
{
    char *end, name[160];
    long long value;
    size_t i, j, k;
    const char *digit = text;
    if (!strcmp(path, "radarDetected")) {
        size_t n = strlen(text);
        if (n % 2 || n / 2 >= sizeof(p->radarDetected)) return 0;
        memset(p->radarDetected, 0, sizeof(p->radarDetected));
        for (i = 0; i < n / 2; ++i) {
            unsigned byte = 0;
            for (j = 0; j < 2; ++j) {
                unsigned char c = (unsigned char)text[2 * i + j];
                unsigned v;
                if (c >= '0' && c <= '9') v = c - '0';
                else if (c >= 'a' && c <= 'f') v = c - 'a' + 10;
                else if (c >= 'A' && c <= 'F') v = c - 'A' + 10;
                else return 0;
                byte = byte * 16 + v;
            }
            if (!byte) return 0;
            p->radarDetected[i] = (char)byte;
        }
        return 1;
    }
    if (*digit == '-') ++digit;
    if (!*digit) return 0;
    for (; *digit; ++digit)
        if (*digit < '0' || *digit > '9') return 0;
    errno = 0;
    value = strtoll(text, &end, 10);
    if (errno || *end) return 0;
    /* Direct typed assignments let the compiler handle packed members safely. */
#define ACS_SET(label, member, lo, hi) \
    if (!strcmp(path, (label))) { \
        if (value < (long long)(lo) || value > (long long)(hi)) return 0; \
        p->member = (__typeof__(p->member))value; return 1; \
    }
#define ACS_ROOT(member, lo, hi) ACS_SET(#member, member, lo, hi)
    ACS_ROOT(enable, 0, 1)
    ACS_ROOT(band, 0, INT_MAX)
    ACS_ROOT(autoChannelEnabled, 0, 1)
    ACS_ROOT(channel, 0, UINT_MAX)
    ACS_ROOT(numSecondaryChannels, 0, COUNT(p->channelSecondary))
    ACS_ROOT(channelWidth, 0, INT_MAX)
    ACS_ROOT(variant, 0, INT_MAX)
    ACS_ROOT(csa_beacon_count, 0, UINT_MAX)
    ACS_ROOT(countryCode, 0, INT_MAX)
    ACS_ROOT(regDomain, 0, UINT_MAX)
    ACS_ROOT(operatingEnvironment, 0, INT_MAX)
    ACS_ROOT(DCSEnabled, 0, 1)
    ACS_ROOT(dtimPeriod, 0, UINT_MAX)
    ACS_ROOT(beaconInterval, 0, UINT_MAX)
    ACS_ROOT(operatingClass, 0, UINT_MAX)
    ACS_ROOT(basicDataTransmitRates, 0, UINT_MAX)
    ACS_ROOT(operationalDataTransmitRates, 0, UINT_MAX)
    ACS_ROOT(fragmentationThreshold, 0, UINT_MAX)
    ACS_ROOT(guardInterval, 0, INT_MAX)
    ACS_ROOT(transmitPower, 0, UINT_MAX)
    ACS_ROOT(rtsThreshold, 0, UINT_MAX)
    ACS_ROOT(factoryResetSsid, 0, 1)
    ACS_ROOT(radioStatsMeasuringRate, 0, UINT_MAX)
    ACS_ROOT(radioStatsMeasuringInterval, 0, UINT_MAX)
    ACS_ROOT(ctsProtection, 0, 1)
    ACS_ROOT(obssCoex, 0, 1)
    ACS_ROOT(stbcEnable, 0, 1)
    ACS_ROOT(greenFieldEnable, 0, 1)
    ACS_ROOT(userControl, 0, UINT_MAX)
    ACS_ROOT(adminControl, 0, UINT_MAX)
    ACS_ROOT(chanUtilThreshold, 0, UINT_MAX)
    ACS_ROOT(chanUtilSelfHealEnable, 0, 1)
    ACS_ROOT(DfsEnabled, 0, 1)
    ACS_ROOT(DfsEnabledBootup, 0, 1)
    ACS_ROOT(EcoPowerDown, 0, 1)
    ACS_ROOT(puncturingInfo.punct_bitmap, 0, USHRT_MAX)
    ACS_ROOT(puncturingInfo.punct_acs_threshold, 0, UCHAR_MAX)
    ACS_ROOT(autoChanRefreshPeriod, 0, UINT_MAX)
    ACS_ROOT(mcs, INT_MIN, INT_MAX)
    ACS_ROOT(amsduEnable, 0, 1)
    ACS_ROOT(DFSTimer, 0, UINT_MAX)
    ACS_ROOT(acs_keep_out_reset, 0, 1)
    ACS_ROOT(numOperatingClasses, 0, COUNT(p->operatingClasses))
    for (i = 0; i < COUNT(p->channelSecondary); ++i) {
        snprintf(name, sizeof(name), "channelSecondary[%zu]", i);
        ACS_SET(name, channelSecondary[i], 0, UINT_MAX)
    }
    for (i = 0; i < COUNT(p->amsduTid); ++i) {
        snprintf(name, sizeof(name), "amsduTid[%zu]", i);
        ACS_SET(name, amsduTid[i], 0, 1)
    }
    for (i = 0; i < COUNT(p->channel_map); ++i) {
        snprintf(name, sizeof(name), "channel_map[%zu].ch_number", i);
        ACS_SET(name, channel_map[i].ch_number, INT_MIN, INT_MAX)
        snprintf(name, sizeof(name), "channel_map[%zu].ch_state", i);
        ACS_SET(name, channel_map[i].ch_state, 0, INT_MAX)
    }
    for (i = 0; i < COUNT(p->operatingClasses); ++i) {
#define ACS_CLASS(member, lo, hi) \
        snprintf(name, sizeof(name), "operatingClasses[%zu]." #member, i); \
        ACS_SET(name, operatingClasses[i].member, lo, hi)
        ACS_CLASS(opClass, 0, UINT_MAX)
        ACS_CLASS(maxTxPower, INT_MIN, INT_MAX)
        ACS_CLASS(numberOfNonOperChan, 0, COUNT(p->operatingClasses[i].nonOperable))
        for (j = 0; j < COUNT(p->operatingClasses[i].nonOperable); ++j) {
            snprintf(name, sizeof(name), "operatingClasses[%zu].nonOperable[%zu]", i, j);
            ACS_SET(name, operatingClasses[i].nonOperable[j], 0, UINT_MAX)
        }
#undef ACS_CLASS
    }
    for (i = 0; i < COUNT(p->channels_per_bandwidth); ++i) {
        snprintf(name, sizeof(name), "channels_per_bandwidth[%zu].chanwidth", i);
        ACS_SET(name, channels_per_bandwidth[i].chanwidth, 0, INT_MAX)
        snprintf(name, sizeof(name), "channels_per_bandwidth[%zu].num_channels_list", i);
        ACS_SET(name, channels_per_bandwidth[i].num_channels_list,
                0, COUNT(p->channels_per_bandwidth[i].channels_list))
        for (j = 0; j < COUNT(p->channels_per_bandwidth[i].channels_list); ++j) {
            snprintf(name, sizeof(name),
                     "channels_per_bandwidth[%zu].channels_list[%zu].num_channels", i, j);
            ACS_SET(name, channels_per_bandwidth[i].channels_list[j].num_channels,
                    0, COUNT(p->channels_per_bandwidth[i].channels_list[j].channels_list))
            for (k = 0; k < COUNT(p->channels_per_bandwidth[i].channels_list[j].channels_list); ++k) {
                snprintf(name, sizeof(name),
                         "channels_per_bandwidth[%zu].channels_list[%zu].channels_list[%zu]", i, j, k);
                ACS_SET(name, channels_per_bandwidth[i].channels_list[j].channels_list[k],
                        INT_MIN, INT_MAX)
            }
        }
    }
#undef ACS_ROOT
#undef ACS_SET
    return 0;
}

static int acs_apply_updates(wifi_radio_operationParam_t *p, const char *updates)
{
    char copy[ACS_UPDATES_BYTES + 1], *paths[ACS_UPDATES_MAX];
    char *entry, *next, *equal;
    size_t count = 0, i, n;
    if (!updates) return 1;
    n = strlen(updates);
    if (!n || n > ACS_UPDATES_BYTES) return 0;
    memcpy(copy, updates, n + 1);
    entry = copy;
    do {
        next = strchr(entry, ';');
        if (next) *next++ = 0;
        equal = strchr(entry, '=');
        if (!equal || count == ACS_UPDATES_MAX) return 0;
        *equal++ = 0;
        for (i = 0; i < count; ++i)
            if (!strcmp(paths[i], entry)) return 0;
        paths[count++] = entry;
        if (!acs_member_update(p, entry, equal)) return 0;
        entry = next;
    } while (entry);
    return 1;
}
