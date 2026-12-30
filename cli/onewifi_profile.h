#ifndef ONEWIFI_PROFILE_H
#define ONEWIFI_PROFILE_H

#include <ctype.h>
#include <errno.h>
#include <limits.h>

/* Profile parsing is client-local. Only resolved text options cross IPC.
 * Selected strings must be literal tokens (no JSON escapes or whitespace).
 * Other JSON strings, including escaped documentation, are parsed and skipped.
 */
struct pj_node { size_t start, end, next, count; char kind; };
struct pj_doc {
    char *text;
    size_t pos, length, used, capacity;
    struct pj_node *nodes;
};

static void pj_space(struct pj_doc *d)
{
    while (d->pos < d->length && strchr(" \t\r\n", d->text[d->pos]))
        ++d->pos;
}

static int pj_value(struct pj_doc *d, unsigned depth)
{
    size_t id, start;
    char c;
    if (depth > 64 || d->used == d->capacity) return -1;
    pj_space(d);
    if (d->pos == d->length) return -1;
    id = d->used++;
    start = d->pos;
    c = d->text[d->pos++];
    d->nodes[id].start = start;
    d->nodes[id].kind = c;
    if (c == '{' || c == '[') {
        char close = c == '{' ? '}' : ']';
        pj_space(d);
        if (d->pos < d->length && d->text[d->pos] == close) ++d->pos;
        else for (;;) {
            if (c == '{') {
                pj_space(d);
                if (d->pos == d->length || d->text[d->pos] != '"' ||
                    pj_value(d, depth + 1) < 0) return -1;
                pj_space(d);
                if (d->pos == d->length || d->text[d->pos++] != ':') return -1;
            }
            if (pj_value(d, depth + 1) < 0) return -1;
            ++d->nodes[id].count;
            pj_space(d);
            if (d->pos == d->length) return -1;
            if (d->text[d->pos] == close) { ++d->pos; break; }
            if (d->text[d->pos++] != ',') return -1;
        }
    } else if (c == '"') {
        int closed = 0;
        while (d->pos < d->length) {
            unsigned char ch = (unsigned char)d->text[d->pos++];
            if (ch == '"') { closed = 1; break; }
            if (ch < 0x20) return -1;
            if (ch == '\\') {
                unsigned i;
                if (d->pos == d->length) return -1;
                ch = (unsigned char)d->text[d->pos++];
                if (ch == 'u') {
                    for (i = 0; i < 4; ++i)
                        if (d->pos == d->length ||
                            !isxdigit((unsigned char)d->text[d->pos++])) return -1;
                } else if (!strchr("\"\\/bfnrt", ch)) return -1;
            }
        }
        if (!closed) return -1;
    } else if (c == '-' || (c >= '0' && c <= '9')) {
        size_t p = start;
        d->nodes[id].kind = 'n';
        if (d->text[p] == '-') ++p;
        if (p == d->length || !isdigit((unsigned char)d->text[p])) return -1;
        if (d->text[p] == '0') ++p;
        else while (p < d->length && isdigit((unsigned char)d->text[p])) ++p;
        if (p < d->length && d->text[p] == '.') {
            ++p;
            if (p == d->length || !isdigit((unsigned char)d->text[p])) return -1;
            while (p < d->length && isdigit((unsigned char)d->text[p])) ++p;
        }
        if (p < d->length && strchr("eE", d->text[p])) {
            ++p;
            if (p < d->length && strchr("+-", d->text[p])) ++p;
            if (p == d->length || !isdigit((unsigned char)d->text[p])) return -1;
            while (p < d->length && isdigit((unsigned char)d->text[p])) ++p;
        }
        d->pos = p;
    } else {
        const char *literal = c == 't' ? "true" : c == 'f' ? "false" :
                              c == 'n' ? "null" : NULL;
        size_t n = literal ? strlen(literal) : 0;
        if (!literal || n > d->length - start ||
            strncmp(d->text + start, literal, n)) return -1;
        d->pos = start + n;
        d->nodes[id].kind = 'l';
    }
    d->nodes[id].end = d->pos;
    d->nodes[id].next = d->used;
    return (int)id;
}

static int pj_equal(const struct pj_doc *d, size_t id, const char *key)
{
    const struct pj_node *n = &d->nodes[id];
    return n->kind == '"' && n->end - n->start == strlen(key) + 2 &&
           !strncmp(d->text + n->start + 1, key, strlen(key));
}

static int pj_member(const struct pj_doc *d, int object, const char *key)
{
    size_t i;
    int found = -1;
    if (object < 0 || d->nodes[object].kind != '{') return -1;
    for (i = (size_t)object + 1; i < d->nodes[object].next;) {
        size_t value = i + 1;
        if (pj_equal(d, i, key)) {
            if (found >= 0) return -1; /* ambiguous selected field */
            found = (int)value;
        }
        i = d->nodes[value].next;
    }
    return found;
}

static int pj_integer(const struct pj_doc *d, int id, long *out)
{
    char value[32], *end;
    size_t length;
    if (id < 0 || d->nodes[id].kind != 'n') return 0;
    length = d->nodes[id].end - d->nodes[id].start;
    if (length >= sizeof(value)) return 0;
    memcpy(value, d->text + d->nodes[id].start, length);
    value[length] = 0;
    errno = 0;
    *out = strtol(value, &end, 10);
    return !errno && end != value && !*end;
}

/* Returns 1 for a selector, 0 for a literal map, -1 for a malformed selector. */
static int profile_selector(const char *value)
{
    const char *p;
    if (!strncmp(value, "valid", 5)) p = value + 5;
    else if (!strncmp(value, "invalid", 7)) p = value + 7;
    else return 0;
    if (*p < '1' || *p > '9') return -1;
    while (*p >= '0' && *p <= '9') ++p;
    return *p ? -1 : 1;
}

static int profile_map(const char *path, const char *selector,
                       char *radio, size_t radio_cap, char *map, size_t map_cap,
                       char *json, size_t json_cap)
{
    struct pj_doc d = {0};
    FILE *file = NULL;
    long size, case_id, selected_radio;
    const char *digits = selector + (!strncmp(selector, "invalid", 7) ? 7 : 5);
    int negative = !strncmp(selector, "invalid", 7);
    int root, section, cases, maps, entries, selected = -1, ok = 0;
    size_t i, used = 0;
    char *end, key[32];
    if (!json_cap) return 0;
    json[0] = 0;
    errno = 0;
    case_id = strtol(digits, &end, 10);
    if (errno || *end || case_id < 1 || case_id > INT_MAX) goto done;
    file = fopen(path, "rb");
    if (!file || fseek(file, 0, SEEK_END) || (size = ftell(file)) <= 0 ||
        size > 4 * 1024 * 1024 || fseek(file, 0, SEEK_SET)) goto done;
    d.length = (size_t)size;
    d.capacity = d.length / 2 + 2;
    d.text = malloc(d.length + 1);
    d.nodes = calloc(d.capacity, sizeof(*d.nodes));
    if (!d.text || !d.nodes || fread(d.text, 1, d.length, file) != d.length)
        goto done;
    d.text[d.length] = 0;
    root = pj_value(&d, 0);
    pj_space(&d);
    if (root < 0 || d.pos != d.length) goto done;
    section = pj_member(&d, root, "wifi_hal_post_init");
    cases = pj_member(&d, pj_member(&d, section, negative ? "invalid" : "valid"), "cases");
    if (cases < 0 || d.nodes[cases].kind != '[') goto done;
    for (i = (size_t)cases + 1; i < d.nodes[cases].next; i = d.nodes[i].next) {
        long id;
        if (!pj_integer(&d, pj_member(&d, (int)i, "Case_ID"), &id)) goto done;
        if (id == case_id) {
            if (selected >= 0) goto done;
            selected = (int)i;
        }
    }
    if (selected < 0 ||
        !pj_integer(&d, pj_member(&d, pj_member(&d, selected, "parameters"),
                                  "radio_index"), &selected_radio)) goto done;
    if (selected_radio < INT_MIN || selected_radio > INT_MAX ||
        (!negative && selected_radio < 0)) goto done;
    snprintf(radio, radio_cap, "%ld", selected_radio);
    {
        int parameters = pj_member(&d, selected, "parameters");
        /* Five fields describe the legacy fixture. Extended cases are sent
         * as JSON and validated by the dispatcher, never silently dropped.
         * Copy raw JSON spans so spaces in SSIDs/credentials survive.
         */
        if (parameters >= 0 && d.nodes[parameters].count > 5) {
            size_t n = 1;
            if (json_cap < 3) goto done;
            json[0] = '{';
            for (i = (size_t)parameters + 1; i < d.nodes[parameters].next;) {
                size_t value = i + 1;
                if (!pj_equal(&d, i, "vap_name")) {
                    size_t length = d.nodes[value].end - d.nodes[i].start;
                    if (n + (n > 1) + length + 2 > json_cap) goto done;
                    if (n > 1) json[n++] = ',';
                    memcpy(json + n, d.text + d.nodes[i].start, length);
                    n += length;
                }
                i = d.nodes[value].next;
            }
            json[n++] = '}';
            json[n] = 0;
            ok = 1;
            goto done;
        }
    }
    maps = pj_member(&d, section, "remote_vap_maps");
    snprintf(key, sizeof(key), "%ld", case_id);
    entries = pj_member(&d, maps, negative ? selector : key);
    if (entries < 0 || d.nodes[entries].kind != '{' ||
        !d.nodes[entries].count || d.nodes[entries].count > 64) goto done;
    for (i = 1; i <= d.nodes[entries].count; ++i) {
        int entry;
        size_t j, length;
        snprintf(key, sizeof(key), "vap%u", (unsigned)i);
        entry = pj_member(&d, entries, key);
        if (entry < 0 || d.nodes[entry].kind != '"') goto done;
        length = d.nodes[entry].end - d.nodes[entry].start - 2;
        if (!length || used + (i > 1) + length >= map_cap) goto done;
        if (i > 1) map[used++] = ',';
        for (j = d.nodes[entry].start + 1; j < d.nodes[entry].end - 1; ++j) {
            unsigned char c = (unsigned char)d.text[j];
            if (c <= 0x20 || c == '\\' || c == '"' || c >= 0x7f) goto done;
            map[used++] = (char)c;
        }
    }
    map[used] = 0;
    ok = 1;
done:
    if (file) fclose(file);
    free(d.text);
    free(d.nodes);
    if (!ok)
        fprintf(stderr, "Cannot resolve --vap-map=%s from profile %s: check JSON, case ID, radio_index and ordered vap1..vapN entries\n",
                selector, path);
    return ok;
}
#endif
