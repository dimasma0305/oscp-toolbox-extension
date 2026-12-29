/* Shared native extension UI. Keep one NUL-terminated callback per invocation. */
#include <ctype.h>
#include <errno.h>

#define UI_COUNT (sizeof(tools) / sizeof(tools[0]))
#define UI_PAGE 65536ULL
#define UI_LIMIT (4ULL * 1024ULL * 1024ULL)

struct ui_cursor {
    unsigned long long offset;
    unsigned long pid;
    unsigned char prefix[64];
    size_t prefix_len;
};
struct ui_info { char status[24]; unsigned long pid; unsigned long long bytes; char path[4096]; };
static struct ui_cursor ui_cursors[UI_COUNT];
static int ui_selected = -1;

static const char *ui_name(size_t i) { return tools[i].name + 5; }

static void ui_info(size_t i, struct ui_info *info) {
    char line[4600] = {0}; memset(info, 0, sizeof(*info));
    status_one(i, line, sizeof(line));
    if (sscanf(line, "%*s %23s pid=%lu bytes=%llu", info->status, &info->pid, &info->bytes) != 3)
        strcpy(info->status, "UNKNOWN");
    char *path = strstr(line, " log=");
    if (path) { snprintf(info->path, sizeof(info->path), "%s", path + 5); info->path[strcspn(info->path, "\r\n")] = 0; }
}

static void ui_started(size_t i) { memset(&ui_cursors[i], 0, sizeof(ui_cursors[i])); ui_selected = (int)i; }

static int ui_find(const char *name) {
    char *end = NULL;
    long number = strtol(name, &end, 10);
    if (*name && end && !*end && number > 0 && number <= (long)UI_COUNT) return (int)number - 1;
    for (size_t i = 0; i < UI_COUNT; i++)
        if (!strcmp(name, tools[i].name) || !strcmp(name, ui_name(i))) return (int)i;
    return -1;
}

static int ui_default(void) {
    if (ui_selected >= 0) return ui_selected;
    int latest = -1;
    unsigned long long newest = 0;
    for (size_t i = 0; i < UI_COUNT; i++) {
        struct ui_info info; ui_info(i, &info);
        if (!strcmp(info.status, "NOT_STARTED")) continue;
        unsigned long long stamp = ui_log_time(i);
        if (latest < 0 || stamp > newest) { newest = stamp; latest = (int)i; }
    }
    return latest;
}

static void ui_size(char *out, size_t cap, unsigned long long bytes) {
    if (bytes >= 1048576) snprintf(out, cap, "%.1f MiB", (double)bytes / 1048576.0);
    else if (bytes >= 1024) snprintf(out, cap, "%.1f KiB", (double)bytes / 1024.0);
    else snprintf(out, cap, "%llu B", bytes);
}

static int ui_list(int all, sliver_output cb) {
    char text[16384] = " ID  Tool                 Status        Size\n";
    size_t used = strlen(text); unsigned shown = 0; ui_default();
    for (size_t i = 0; i < UI_COUNT; i++) {
        struct ui_info info; ui_info(i, &info);
        if (!all && !strcmp(info.status, "NOT_STARTED")) continue;
        char size[32]; ui_size(size, sizeof(size), info.bytes);
        int n = snprintf(text + used, sizeof(text) - used, "%3u  %-20s %-12s %9s%s\n",
            (unsigned)i + 1, ui_name(i), info.status, size, (int)i == ui_selected ? "  <- selected" : "");
        if (n < 0 || (size_t)n >= sizeof(text) - used) break;
        used += (size_t)n; shown++;
    }
    snprintf(text + used, sizeof(text) - used, "%s\nSelect and read: oscp-tool use <ID|NAME>\nRead selected:   oscp-tool output\nAll tools:       oscp-tool list --all\n",
        shown ? "" : "No recorded runs. Start a tool first, for example oscp-winpeas or oscp-linpeas.");
    return emit(cb, text);
}

static int ui_encoding(const unsigned char *p, size_t n) {
    if (n >= 2 && p[0] == 255 && p[1] == 254) return 1;
    if (n >= 2 && p[0] == 254 && p[1] == 255) return 2;
    unsigned odd = 0, even = 0; size_t pairs = n / 2;
    for (size_t i = 0; i + 1 < n; i += 2) { even += p[i] == 0; odd += p[i+1] == 0; }
    if (pairs >= 4 && odd * 3 > pairs && even * 8 < pairs) return 1;
    if (pairs >= 4 && even * 3 > pairs && odd * 8 < pairs) return 2;
    return 0;
}

static size_t ui_codepoint(char *out, unsigned code) {
    if (!code) { out[0] = '\\'; out[1] = '0'; return 2; }
    if (code < 128) { out[0] = (char)code; return 1; }
    if (code < 2048) { out[0] = (char)(192 | (code >> 6)); out[1] = (char)(128 | (code & 63)); return 2; }
    if (code < 65536) { out[0] = (char)(224 | (code >> 12)); out[1] = (char)(128 | ((code >> 6) & 63)); out[2] = (char)(128 | (code & 63)); return 3; }
    out[0] = (char)(240 | (code >> 18)); out[1] = (char)(128 | ((code >> 12) & 63));
    out[2] = (char)(128 | ((code >> 6) & 63)); out[3] = (char)(128 | (code & 63)); return 4;
}

static unsigned ui_unit(const unsigned char *p, int encoding) {
    return encoding == 1 ? (unsigned)p[0] | ((unsigned)p[1] << 8) : ((unsigned)p[0] << 8) | p[1];
}

static unsigned ui_invalid_byte(unsigned char c, int winpeas) {
#ifdef _WIN32
    if (winpeas && c >= 128) {
        wchar_t wide;
        if (MultiByteToWideChar(437, 0, (const char *)&c, 1, &wide, 1) == 1) return (unsigned)wide;
    }
#else
    (void)c; (void)winpeas;
#endif
    return 0xfffd;
}

static int ui_invalid_utf8(const unsigned char *raw, size_t n, int more) {
    for (size_t at = 0; at < n;) {
        unsigned c = raw[at];
        if (c < 128) { at++; continue; }
        size_t count = c >= 194 && c <= 223 ? 2 : c >= 224 && c <= 239 ? 3 : c >= 240 && c <= 244 ? 4 : 0;
        if (!count) return 1;
        if (n - at < count) return more ? 0 : 1;
        unsigned code = c & (count == 2 ? 31 : count == 3 ? 15 : 7);
        for (size_t j = 1; j < count; j++) {
            if ((raw[at+j] & 192) != 128) return 1;
            code = (code << 6) | (raw[at+j] & 63);
        }
        if ((count == 2 && code < 128) || (count == 3 && code < 2048) ||
            (count == 4 && code < 65536) || code > 0x10ffff || (code >= 0xd800 && code <= 0xdfff)) return 1;
        at += count;
    }
    return 0;
}

/* Return bytes consumed separately from rendered length, preserving split characters. */
static char *ui_decode(const unsigned char *raw, size_t n, int encoding, int winpeas, int oem, int first,
                       int more, size_t *consumed) {
    char *text = malloc(n * 4 + 8); if (!text) return NULL;
    size_t at = 0, used = 0;
    if (first && encoding && n >= 2 && ui_unit(raw, encoding) == 0xfeff) at = 2;
    if (first && !encoding && n >= 3 && !memcmp(raw, "\xef\xbb\xbf", 3)) at = 3;
    while (at < n) {
        /* WinPEAS writes NUL-filled progress gaps to redirected stdout. Keep the raw log unchanged. */
        if (winpeas && !encoding && raw[at] == 0) { at++; continue; }
        unsigned code; size_t count;
        if (encoding) {
            if (n - at < 2) { if (more) break; code = 0xfffd; count = 1; }
            else {
                code = ui_unit(raw + at, encoding); count = 2;
                if (code >= 0xd800 && code <= 0xdbff) {
                    if (n - at < 4 && more) break;
                    unsigned low = n - at >= 4 ? ui_unit(raw + at + 2, encoding) : 0;
                    if (low >= 0xdc00 && low <= 0xdfff) { code = 0x10000 + ((code - 0xd800) << 10) + low - 0xdc00; count = 4; }
                    else code = 0xfffd;
                } else if (code >= 0xdc00 && code <= 0xdfff) code = 0xfffd;
            }
        } else {
            unsigned c = raw[at]; count = c < 128 ? 1 : c >= 194 && c <= 223 ? 2 : c <= 239 && c >= 224 ? 3 : c >= 240 && c <= 244 ? 4 : 1;
            if (oem && c >= 128) count = 1;
            code = count == 1 ? (c < 128 ? c : ui_invalid_byte((unsigned char)c, winpeas)) : c & (count == 2 ? 31 : count == 3 ? 15 : 7);
            if (n - at < count) { if (more) break; code = ui_invalid_byte((unsigned char)c, winpeas); count = 1; }
            else if (count > 1) {
                int valid = 1;
                for (size_t j = 1; j < count; j++) { if ((raw[at+j] & 192) != 128) valid = 0; code = (code << 6) | (raw[at+j] & 63); }
                if (!valid || (count == 2 && code < 128) || (count == 3 && code < 2048) ||
                    (count == 4 && code < 65536) || code > 0x10ffff || (code >= 0xd800 && code <= 0xdfff)) { code = ui_invalid_byte((unsigned char)c, winpeas); count = 1; }
            }
        }
        used += ui_codepoint(text + used, code); at += count;
    }
    text[used] = 0; *consumed = at; return text;
}

/* Apply terminal backspaces from WinPEAS's animated progress line before Sliver displays it. */
static void ui_backspaces(char *text) {
    char *write = text;
    for (char *read = text; *read; read++) {
        if (*read == '\b') {
            if (write > text && write[-1] != '\n' && write[-1] != '\r') {
                do { write--; } while (write > text && ((unsigned char)*write & 192) == 128);
            }
        } else *write++ = *read;
    }
    *write = 0;
}

static char *ui_lines(char *text, int mode, unsigned lines) {
    if (mode == 2) {
        unsigned found = 0;
        for (char *p = text; *p; p++) if (*p == '\n' && ++found == lines) { p[1] = 0; break; }
    } else if (mode == 3) {
        size_t len = strlen(text), at = len; unsigned found = 0;
        if (at && text[at-1] == '\n') at--;
        while (at) { if (text[at-1] == '\n' && ++found == lines) return text + at; at--; }
    }
    return text;
}

static int ui_output(int index, int mode, unsigned lines, int reset, unsigned wait, const char *result, sliver_output cb) {
    if (index < 0) return ui_list(0, cb);
    struct ui_info info; ui_info((size_t)index, &info);
    struct ui_cursor *cursor = &ui_cursors[index];
    if (reset) memset(cursor, 0, sizeof(*cursor));
    FILE *file = NULL; unsigned char probe[512]; size_t sample = 0;
    for (unsigned poll = 0; ; poll++) {
        file = ui_open_log((size_t)index);
        if (file) {
            sample = fread(probe, 1, sizeof(probe), file);
            if (UI_SEEK(file, 0, SEEK_END)) { fclose(file); return emit(cb, "ERROR: cannot seek the tool log\n"); }
            long long length = (long long)UI_TELL(file);
            if (length < 0) { fclose(file); return emit(cb, "ERROR: cannot read the tool log size\n"); }
            info.bytes = (unsigned long long)length;
            if (cursor->pid != info.pid || cursor->offset > info.bytes ||
                (cursor->prefix_len && (sample < cursor->prefix_len || memcmp(probe, cursor->prefix, cursor->prefix_len))))
                memset(cursor, 0, sizeof(*cursor));
            if (info.bytes > cursor->offset || mode || poll >= wait * 5) break;
            fclose(file); file = NULL;
        } else if (poll >= wait * 5) break;
        ui_pause(); ui_info((size_t)index, &info);
    }
    if (!file) {
        char message[4600]; snprintf(message, sizeof(message), "%s | %s\nLog unavailable: %s\nLog: %s\n",
            ui_name(index), info.status, strerror(errno), info.path);
        return emit(cb, message);
    }
    int encoding = ui_encoding(probe, sample);
    int winpeas = !strcmp(ui_name((size_t)index), "winpeas") || !strcmp(ui_name((size_t)index), "winpeas-bat");
    unsigned long long start = mode ? 0 : cursor->offset;
    if (mode == 3 && info.bytes > UI_LIMIT) start = info.bytes - UI_LIMIT;
    if (encoding) start -= start % 2;
    unsigned long long remaining = info.bytes - start;
    size_t wanted = (size_t)(remaining < (mode ? UI_LIMIT : UI_PAGE) ? remaining : (mode ? UI_LIMIT : UI_PAGE));
    unsigned char *raw = malloc(wanted + 4);
    if (!raw) { fclose(file); return emit(cb, "ERROR: out of memory reading the log\n"); }
    if (UI_SEEK(file, (long long)start, SEEK_SET)) { free(raw); fclose(file); return emit(cb, "ERROR: cannot seek the log page\n"); }
    size_t count = fread(raw, 1, wanted, file); int failed = ferror(file); fclose(file);
    if (failed) { free(raw); return emit(cb, "ERROR: failed reading the tool log\n"); }
    size_t consumed = 0;
    int more_input = start + count < info.bytes || !strcmp(info.status, "RUNNING");
    int oem = winpeas && !encoding && ui_invalid_utf8(raw, count, more_input);
    char *decoded = ui_decode(raw, count, encoding, winpeas, oem, start == 0, more_input, &consumed);
    free(raw); if (!decoded) return emit(cb, "ERROR: out of memory decoding the log\n");
    if (winpeas) ui_backspaces(decoded);
    char *body = ui_lines(decoded, mode, lines);
    if (!mode || mode == 4) {
        cursor->offset = start + consumed; cursor->pid = info.pid;
        cursor->prefix_len = sample < sizeof(cursor->prefix) ? sample : sizeof(cursor->prefix);
        memcpy(cursor->prefix, probe, cursor->prefix_len);
    }
    char size[32], header[5600]; ui_size(size, sizeof(size), info.bytes);
    int more = start + consumed < info.bytes;
    snprintf(header, sizeof(header), "%s | %s | pid=%lu | %s\n%sbytes %llu-%llu of %llu%s\n\n",
        ui_name(index), info.status, info.pid, size, mode && mode != 4 ? "Preview: " : "Read: ", start, start + consumed, info.bytes,
        more ? " | more available" : "");
    if (result) {
        snprintf(header, sizeof(header), "%s | %s\nCaptured: %s (%llu bytes)\nLog: %s\n%s\n\n",
            ui_name(index), result, size, info.bytes, info.path,
            more ? "Output capped at 4 MiB; complete output is in the log." : "");
    }
    const char *notice = !*body && result && strstr(result, "still running") ? "[No output captured yet; process is still running.]\n" :
        !*body && result ? "[No output was produced.]\n" : !*body ? "[No new output. Caught up. Replay: oscp-tool-output all. Wait: oscp-tool-output wait 10.]\n" : "";
    const char *hint = more && !result ? "\n[More output: run oscp-tool-output again. Replay: oscp-tool-output all.]\n" : "";
    size_t length = strlen(header) + strlen(body) + strlen(notice) + strlen(hint);
    char *message = malloc(length + 1);
    if (!message) { free(decoded); return emit(cb, "ERROR: out of memory formatting output\n"); }
    snprintf(message, length + 1, "%s%s%s%s", header, body, notice, hint);
    /* One callback: separate header/body callbacks can lose the body in Sliver. */
    if (cb) cb(message, (int)length);
    free(message); free(decoded); return 0;
}

static const char *ui_help =
    "oscp-tool versions              Show packaged upstream versions and integrity status\n"
    "oscp-tool                       List recorded runs (unused tools hidden)\n"
    "oscp-tool list --all            Include tools that have never run\n"
    "oscp-tool use <ID|NAME>          Select a run and show its output\n"
    "oscp-tool output                Read the next unread page of the selected run\n"
    "oscp-tool output --all          Replay from the top (up to 4 MiB)\n"
    "oscp-tool output --head 40      Preview the first 40 lines\n"
    "oscp-tool output --tail 40      Preview the last 40 lines\n"
    "oscp-tool output --reset        Reset the reader and display the first page\n"
    "oscp-tool output --wait 10      Wait up to 10 seconds for new output\n"
    "oscp-tool path                  Show the selected log and Loot command\n"
    "Names accept winpeas or oscp-winpeas; numbers match the list.\n"
    "Selection and read positions belong to this loaded extension instance.\n"
    "Legacy oscp-tool-output/oscp-linux-output accept the same output options.\n";

static int ui_versions(sliver_output cb) {
    FILE *file = ui_open_versions();
    if (!file) return emit(cb, "No packaged version inventory is staged yet. Run a tool from this package, then oscp-tool versions.\n");
    char *text = malloc(262146);
    if (!text) { fclose(file); return emit(cb, "ERROR: out of memory reading versions\n"); }
    size_t count = fread(text, 1, 262145, file); int failed = ferror(file); fclose(file);
    if (failed || count > 262144 || memchr(text, 0, count)) {
        free(text); return emit(cb, "ERROR: invalid or overlong version inventory\n");
    }
    text[count] = 0;
    emit(cb, text); free(text); return 0;
}

static int ui_dispatch(char *args, uint32_t size, sliver_output cb, int legacy) {
    if (size > 1024 || (size && !args)) return emit(cb, "ERROR: invalid or overlong options\n");
    char input[1025] = {0}; if (size) memcpy(input, args, size);
    if (strlen(input) != size) return emit(cb, "ERROR: options contain embedded NUL bytes\n");
    char *words[32]; size_t n = 0; char *p = input;
    while (*p) { while (isspace((unsigned char)*p)) p++; if (!*p) break; if (n == 32) return emit(cb, "ERROR: too many options\n"); words[n++] = p; while (*p && !isspace((unsigned char)*p)) p++; if (*p) *p++ = 0; }
    if (!legacy && n == 1 && !strcmp(words[0], "versions")) return ui_versions(cb);
    size_t at = 0; int action = legacy, mode = 0, reset = 0, all = 0, index = -1; unsigned lines = 40, wait = 0;
    /* action: 0=list, 1=output, 2=status, 3=path, 4=use */
    if (!legacy && n && words[0][0] != '-') {
        if (!strcmp(words[0], "list") || !strcmp(words[0], "status")) action = 0;
        else if (!strcmp(words[0], "output") || !strcmp(words[0], "read")) action = 1;
        else if (!strcmp(words[0], "use")) action = 4;
        else if (!strcmp(words[0], "path")) action = 3;
        else if (!strcmp(words[0], "help")) return emit(cb, ui_help);
        else if ((index = ui_find(words[0])) >= 0) action = 4;
        else return emit(cb, "ERROR: unknown action. Use oscp-tool help.\n");
        at++;
    }
    while (at < n) {
        char *word = words[at++];
        /* Plain positional actions work with stock Armory manifests. */
        if (!strcmp(word, "all")) word = "--all";
        else if (!strcmp(word, "tail")) word = "--tail";
        else if (!strcmp(word, "head")) word = "--head";
        else if (!strcmp(word, "wait")) word = "--wait";
        else if (!strcmp(word, "reset")) word = "--reset";
        else if (!strcmp(word, "path")) word = "--path";
        else if (!strcmp(word, "list")) word = "--list";
        if (!strcmp(word, "--help") || !strcmp(word, "-h")) return emit(cb, ui_help);
        if (!strcmp(word, "--list")) { action = 0; continue; }
        if (!strcmp(word, "--path")) { action = 3; continue; }
        if (!strcmp(word, "--all") || !strcmp(word, "-a")) { all = 1; if (action == 1 || action == 4) mode = 1; continue; }
        if (!strcmp(word, "--reset") || !strcmp(word, "-r")) { reset = 1; if (!action) action = 1; continue; }
        if (!strcmp(word, "--head") || !strcmp(word, "--tail") || !strcmp(word, "--wait")) {
            if (at >= n) return emit(cb, "ERROR: --head/--tail require 1-10000 lines; --wait requires 0-45 seconds\n");
            char *end; long value = strtol(words[at++], &end, 10); int waiting = !strcmp(word, "--wait");
            if (*end || value < (waiting ? 0 : 1) || value > (waiting ? 45 : 10000))
                return emit(cb, "ERROR: invalid line count or wait duration\n");
            if (waiting) wait = (unsigned)value;
            else { lines = (unsigned)value; mode = !strcmp(word, "--head") ? 2 : 3; }
            if (!action) action = 1;
            continue;
        }
        if (!strcmp(word, "--tool") || !strcmp(word, "--use")) {
            if (at >= n) return emit(cb, "ERROR: supply a tool name or list ID\n");
            if (!strcmp(word, "--use")) action = 4;
            else if (!action) action = 1;
            word = words[at++];
        }
        if (index >= 0 || word[0] == '-' || (index = ui_find(word)) < 0)
            return emit(cb, "ERROR: unknown tool or option. Use oscp-tool help or oscp-tool list --all.\n");
    }
    if (index >= 0) ui_selected = index;
    if (action == 4 && index < 0) return ui_list(0, cb);
    if (action == 0 || (action == 2 && index < 0)) return ui_list(all, cb);
    if (index < 0) index = ui_default();
    if (index < 0) return ui_list(0, cb);
    if (action == 3 || action == 2) {
        struct ui_info info; ui_info((size_t)index, &info); char message[9000];
        snprintf(message, sizeof(message), "%s | %s | pid=%lu | bytes=%llu\nLog: %s\nloot remote --name %s --file-type text '%s'\n",
            ui_name(index), info.status, info.pid, info.bytes, info.path, ui_name(index), info.path);
        return emit(cb, message);
    }
    if (action == 4 && !mode) mode = 4; /* Selecting a run displays it in one read, up to 4 MiB. */
    return ui_output(index, mode, lines, reset, wait, NULL, cb);
}
