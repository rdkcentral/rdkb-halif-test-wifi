/* A single typed field override for one report. Numeric values are decimal;
 * ULONG_MAX is evaluated on the DUT, not on the controller. Byte arrays and
 * strings use hex; "-" denotes an empty SSID. Presence follows the field.
 * These are representation bounds, not regulatory/802.11 validity checks. */
static int neighbor_unsigned(const char *text, unsigned long max, unsigned long *value)
{
    const char *p;
    char *end;
    if (!text || !*text) return 0;
    if (!strcmp(text, "ULONG_MAX")) {
        if (max != ULONG_MAX) return 0;
        *value = ULONG_MAX;
        return 1;
    }
    for (p = text; *p; ++p) if (*p < '0' || *p > '9') return 0;
    errno = 0;
    *value = strtoul(text, &end, 10);
    return !errno && !*end && *value <= max;
}

static int neighbor_field(wifi_NeighborReport_t *r, const char *key, const char *text)
{
    unsigned long value;
    unsigned char bytes[32];
    int n;
    if (!key || !text) return 0;
#define NR_NUM(member, min, max, present) \
    if (!strcmp(key, #member)) { \
        if (!neighbor_unsigned(text, max, &value) || value < (unsigned long)(min)) return 0; \
        r->member = (__typeof__(r->member))value; present; return 1; \
    }
#define NR_BYTES(member, present) \
    if (!strcmp(key, #member)) { \
        n = parse_hex_bytes(text, bytes, sizeof(bytes)); \
        if (n != (int)sizeof(r->member)) return 0; \
        memcpy(r->member, bytes, sizeof(r->member)); present; return 1; \
    }
    NR_BYTES(bssid, (void)0)
    NR_NUM(info, 0, UINT_MAX, (void)0)
    NR_NUM(opClass, 1, 255, (void)0)
    NR_NUM(channel, 1, 233, (void)0)
    NR_NUM(phyTable, 0, 255, (void)0)
    NR_NUM(tsfInfo.offset, 0, 65535, r->tsfPresent = 1)
    NR_NUM(tsfInfo.interval, 0, 65535, r->tsfPresent = 1)
    NR_NUM(bssTransitionCandidatePreference.preference, 0, 255,
           r->bssTransitionCandidatePreferencePresent = 1)
    NR_NUM(btmTerminationDuration.tsf, 0, ULONG_MAX, r->btmTerminationDurationPresent = 1)
    NR_NUM(btmTerminationDuration.duration, 0, 65535, r->btmTerminationDurationPresent = 1)
    NR_NUM(bearing.bearing, 0, 65535, r->bearingPresent = 1)
    NR_NUM(bearing.dist, 0, UINT_MAX, r->bearingPresent = 1)
    NR_NUM(bearing.height, 0, 65535, r->bearingPresent = 1)
    NR_NUM(wideBandwidthChannel.bandwidth, 0, 255, r->wideBandWidthChannelPresent = 1)
    NR_NUM(wideBandwidthChannel.centerSeg0, 0, 255, r->wideBandWidthChannelPresent = 1)
    NR_NUM(wideBandwidthChannel.centerSeg1, 0, 255, r->wideBandWidthChannelPresent = 1)
    NR_NUM(htCaps.info, 0, 65535, r->htCapsPresent = 1)
    NR_NUM(htCaps.ampduParams, 0, 255, r->htCapsPresent = 1)
    NR_BYTES(htCaps.mcs, r->htCapsPresent = 1)
    NR_NUM(htCaps.extended, 0, 65535, r->htCapsPresent = 1)
    NR_NUM(htCaps.txBeamCaps, 0, UINT_MAX, r->htCapsPresent = 1)
    NR_NUM(htCaps.aselCaps, 0, 255, r->htCapsPresent = 1)
    NR_NUM(vbhtCaps.info, 0, UINT_MAX, r->vhtCapsPresent = 1)
    NR_NUM(vbhtCaps.mcs, 0, 65535, r->vhtCapsPresent = 1)
    NR_NUM(vbhtCaps.rxHighestSupportedRate, 0, 65535, r->vhtCapsPresent = 1)
    NR_NUM(vbhtCaps.txVHTmcs, 0, 65535, r->vhtCapsPresent = 1)
    NR_NUM(vbhtCaps.txHighestSupportedRate, 0, 65535, r->vhtCapsPresent = 1)
    NR_NUM(htOp.primary, 1, 233, r->htOpPresent = 1)
    NR_BYTES(htOp.opInfo, r->htOpPresent = 1)
    NR_BYTES(htOp.mcs, r->htOpPresent = 1)
    NR_NUM(vhtOp.opInfo.bandwidth, 0, 255, r->vhtOpPresent = 1)
    NR_NUM(vhtOp.opInfo.centerSeg0, 0, 255, r->vhtOpPresent = 1)
    NR_NUM(vhtOp.opInfo.centerSeg1, 0, 255, r->vhtOpPresent = 1)
    NR_NUM(vhtOp.mcs_nss, 0, 65535, r->vhtOpPresent = 1)
    NR_NUM(secondaryChannelOffset.secondaryChOffset, 0, 255,
           r->secondaryChannelOffsetPresent = 1)
    NR_BYTES(rmEnabledCaps.capabilities, r->rmEnabledCapsPresent = 1)
    NR_BYTES(vendorSpecific.oui, r->vendorSpecificPresent = 1)
    NR_BYTES(vendorSpecific.buff, r->vendorSpecificPresent = 1)
    NR_NUM(msmtPilotTransmission.pilot, 0, 255, r->msmtPilotTransmissionPresent = 1)
    NR_BYTES(msmtPilotTransmission.vendorSpecific.oui, r->msmtPilotTransmissionPresent = 1)
    NR_BYTES(msmtPilotTransmission.vendorSpecific.buff, r->msmtPilotTransmissionPresent = 1)
#define NR_FLAG(member) NR_NUM(member, 0, 1, (void)0)
    NR_FLAG(tsfPresent)
    NR_FLAG(condensedCountrySringPresent)
    NR_FLAG(bssTransitionCandidatePreferencePresent)
    NR_FLAG(btmTerminationDurationPresent)
    NR_FLAG(bearingPresent)
    NR_FLAG(wideBandWidthChannelPresent)
    NR_FLAG(htCapsPresent)
    NR_FLAG(vhtCapsPresent)
    NR_FLAG(htOpPresent)
    NR_FLAG(vhtOpPresent)
    NR_FLAG(secondaryChannelOffsetPresent)
    NR_FLAG(rmEnabledCapsPresent)
    NR_FLAG(msmtPilotTransmissionPresent)
    NR_FLAG(vendorSpecificPresent)
#undef NR_FLAG
#undef NR_BYTES
#undef NR_NUM
    if (!strcmp(key, "target_ssid")) {
        if (!strcmp(text, "-")) { memset(r->target_ssid, 0, sizeof(r->target_ssid)); return 1; }
        n = parse_hex_bytes(text, bytes, sizeof(bytes));
        if (n < 1 || n >= (int)sizeof(r->target_ssid) || memchr(bytes, 0, n)) return 0;
        memset(r->target_ssid, 0, sizeof(r->target_ssid));
        memcpy(r->target_ssid, bytes, n);
        return 1;
    }
    if (!strcmp(key, "condensedCountryStr.condensedStr")) {
        n = parse_hex_bytes(text, bytes, sizeof(bytes));
        if (n != 2 || bytes[0] < 'A' || bytes[0] > 'Z' ||
            bytes[1] < 'A' || bytes[1] > 'Z') return 0;
        memcpy(r->condensedCountryStr.condensedStr, bytes, 2);
        r->condensedCountryStr.condensedStr[2] = 0;
        r->condensedCountrySringPresent = 1;
        return 1;
    }
    return 0;
}
