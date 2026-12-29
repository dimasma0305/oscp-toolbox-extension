#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include <wordexp.h>

/* Keep native tool adapters loadable on older glibc hosts when built on Kali. */
#ifndef TOOLBOX_UPLOAD
extern int __isoc99_sscanf(const char *, const char *, ...);
extern int __isoc99_fscanf(FILE *, const char *, ...);
extern long oscp_strtol(const char *, char **, int) __asm__("strtol");
#define sscanf __isoc99_sscanf
#define fscanf __isoc99_fscanf
#define strtol oscp_strtol
static int oscp_stat(const char *path, struct stat *attrs) {
    return (int)syscall(SYS_newfstatat, AT_FDCWD, path, attrs, 0);
}
#define stat(path, attrs) oscp_stat(path, attrs)
#endif

typedef int (*sliver_output)(char *, int);
extern const unsigned char toolkit_start[], toolkit_end[];
#ifndef OSCP_CORE_STAGE
#define OSCP_CORE_STAGE "/tmp/oscp-linux-tools-1.0.1"
#endif
#ifndef OSCP_UPLOAD_FORMAT
#define OSCP_UPLOAD_FORMAT "/tmp/oscp-upload-linux-%lu-1.1.0"
#endif
#ifdef TOOLBOX_UPLOAD
#include "upload-linux-files.h"
#define UPLOAD_COUNT (sizeof(upload_files) / sizeof(upload_files[0]))
static char upload_stage[128];
static const char *stage_dir = upload_stage;
#else
static const char *stage_dir = OSCP_CORE_STAGE;
#endif

struct tool { const char *name; const char *file; int shell; int ligolo; };
static const struct tool tools[] = {
    {"oscp-linpeas", "linpeas.sh", 1, 0},
    {"oscp-lse", "lse.sh", 1, 0},
    {"oscp-pspy", "pspy64", 0, 0},
    {"oscp-ligolo-agent", "ligolo-agent", 0, 1},
    {"oscp-les", "linux-exploit-suggester.sh", 2, 0},
    {"oscp-syft", "syft", 0, 0},
    {"oscp-grype", "grype", 0, 0},
};

static int emit(sliver_output cb, const char *message) {
    if (cb && message) cb((char *)message, (int)strlen(message));
    return 0;
}

static int join(char *out, size_t cap, const char *leaf) {
    int n = snprintf(out, cap, "%s/%s", stage_dir, leaf);
    return n > 0 && (size_t)n < cap;
}

#ifdef TOOLBOX_UPLOAD
/* The uploader is amd64-only. Use the stable kernel stat ABI to avoid requiring
 * the GLIBC_2.33 lstat wrapper when building on a recent Kali host. */
static int upload_lstat(const char *path, struct stat *attrs) {
    return (int)syscall(SYS_newfstatat, AT_FDCWD, path, attrs, AT_SYMLINK_NOFOLLOW);
}

static int upload_complete(void) {
    for (size_t i = 0; i < UPLOAD_COUNT; i++) {
        char path[256]; struct stat attrs;
        if (!join(path, sizeof(path), upload_files[i].name) || upload_lstat(path, &attrs) < 0 ||
            !S_ISREG(attrs.st_mode) || attrs.st_uid != geteuid() ||
            (unsigned long long)attrs.st_size != upload_files[i].size) return 0;
        if (strcmp(upload_files[i].name, "README.md") && strcmp(upload_files[i].name, "tool-versions.json") && !(attrs.st_mode & S_IXUSR)) return 0;
    }
    return 1;
}
#endif

static int ensure_staged(sliver_output cb) {
#ifdef TOOLBOX_UPLOAD
    if (!*upload_stage) snprintf(upload_stage, sizeof(upload_stage),
        OSCP_UPLOAD_FORMAT, (unsigned long)geteuid());
    if (mkdir(stage_dir, 0700) < 0 && errno != EEXIST) return emit(cb, "ERROR: cannot create tool directory\n");
    struct stat attrs;
    if (upload_lstat(stage_dir, &attrs) < 0 || !S_ISDIR(attrs.st_mode) ||
        attrs.st_uid != geteuid() || (attrs.st_mode & 0077))
        return emit(cb, "ERROR: upload path must be a private directory owned by the session user\n");
    for (size_t i = 0; i < UPLOAD_COUNT; i++) {
        char path[256];
        if (!join(path, sizeof(path), upload_files[i].name)) return emit(cb, "ERROR: upload path too long\n");
        if (upload_lstat(path, &attrs) == 0 && (!S_ISREG(attrs.st_mode) || attrs.st_uid != geteuid() || attrs.st_nlink != 1))
            return emit(cb, "ERROR: existing upload file is not a regular session-owned file\n");
    }
    if (upload_complete()) return 1;
#else
    char sentinel[256];
    if (!join(sentinel, sizeof(sentinel), ".complete")) return emit(cb, "ERROR: stage path too long\n");
    if (access(sentinel, R_OK) == 0) return 1;
    if (mkdir(stage_dir, 0700) < 0 && errno != EEXIST) return emit(cb, "ERROR: cannot create tool directory\n");
#endif
    char archive[256];
    if (!join(archive, sizeof(archive), "toolkit.tar.gz")) return emit(cb, "ERROR: archive path too long\n");
#ifdef TOOLBOX_UPLOAD
    if (upload_lstat(archive, &attrs) == 0 && (!S_ISREG(attrs.st_mode) || attrs.st_uid != geteuid() || attrs.st_nlink != 1))
        return emit(cb, "ERROR: archive path is not a regular session-owned file\n");
    int file = open(archive, O_CREAT | O_TRUNC | O_WRONLY | O_NOFOLLOW | O_CLOEXEC, 0600);
#else
    int file = open(archive, O_CREAT | O_TRUNC | O_WRONLY, 0600);
#endif
    if (file < 0) return emit(cb, "ERROR: cannot write embedded archive\n");
    const unsigned char *ptr = toolkit_start;
    size_t remaining = (size_t)(toolkit_end - toolkit_start);
    while (remaining) {
        ssize_t n = write(file, ptr, remaining);
        if (n <= 0) { close(file); return emit(cb, "ERROR: incomplete archive write\n"); }
        ptr += n; remaining -= (size_t)n;
    }
    close(file);
    pid_t pid = fork();
    if (pid < 0) return emit(cb, "ERROR: cannot start extraction\n");
    if (pid == 0) {
#ifdef TOOLBOX_UPLOAD
        unsetenv("TAR_OPTIONS");
        execl("/bin/tar", "tar", "-xzf", archive, "--no-same-owner", "-C", stage_dir, (char *)NULL);
#else
        execl("/bin/tar", "tar", "-xzf", archive, "-C", stage_dir, (char *)NULL);
#endif
        _exit(127);
    }
    int status = 0;
    char check[256];
    if (!join(check, sizeof(check), "linpeas.sh") ||
        waitpid(pid, &status, 0) < 0 || !WIFEXITED(status) || WEXITSTATUS(status) != 0 || access(check, R_OK) != 0)
        return emit(cb, "ERROR: archive extraction failed\n");
    char binary[256];
    if (join(binary, sizeof(binary), "pspy64")) chmod(binary, 0700);
    if (join(binary, sizeof(binary), "ligolo-agent")) chmod(binary, 0700);
    if (join(binary, sizeof(binary), "syft")) chmod(binary, 0700);
    if (join(binary, sizeof(binary), "grype")) chmod(binary, 0700);
#ifdef TOOLBOX_UPLOAD
    if (!upload_complete()) return emit(cb, "ERROR: toolkit inventory incomplete after extraction\n");
    unlink(archive);
    return 1;
#else
    file = open(sentinel, O_CREAT | O_TRUNC | O_WRONLY, 0600);
    if (file < 0) return emit(cb, "ERROR: cannot mark extraction complete\n");
    close(file);
    return 1;
#endif
}

#ifdef TOOLBOX_UPLOAD
__attribute__((visibility("default"))) int OsCpUpload(char *args, uint32_t size, sliver_output cb) {
    (void)args;
    if (size) return emit(cb, "ERROR: oscp-upload takes no positional arguments\n");
    if (!ensure_staged(cb)) return 0;
    unsigned long long bytes = 0;
    for (size_t i = 0; i < UPLOAD_COUNT; i++) bytes += upload_files[i].size;
    char message[768];
    snprintf(message, sizeof(message),
        "READY linux/amd64 files=%u bytes=%llu\nPath: %s\nVerified expected file sizes. No tools or agents were started.\n",
        (unsigned)UPLOAD_COUNT, bytes, stage_dir);
    return emit(cb, message);
}
#endif

#ifndef TOOLBOX_UPLOAD
static void ui_started(size_t index);
static int process_info(pid_t pid, unsigned long long *start, char *state) {
    char path[64], line[1024];
    snprintf(path, sizeof(path), "/proc/%ld/stat", (long)pid);
    FILE *file = fopen(path, "r");
    if (!file) return 0;
    int ok = fgets(line, sizeof(line), file) != NULL;
    fclose(file);
    if (!ok) return 0;
    char *rest = strrchr(line, ')');
    if (!rest || rest[1] != ' ') return 0;
    char *save = NULL;
    for (int field = 3; field <= 22; field++) {
        char *value = strtok_r(field == 3 ? rest + 2 : NULL, " ", &save);
        if (!value) return 0;
        if (field == 3) *state = value[0];
        if (field == 22) { unsigned long long v = 0; for (char *p = value; *p >= '0' && *p <= '9'; p++) v = v * 10 + (*p - '0'); *start = v; }
    }
    return 1;
}

static int completed_tool(size_t index, const char *result, sliver_output cb);
#ifndef OSCP_TOOL_WAIT_MS
#define OSCP_TOOL_WAIT_MS 30000
#endif
#ifndef OSCP_SCAN_WAIT_MS
#define OSCP_SCAN_WAIT_MS 20000
#endif
#ifndef OSCP_FOLLOW_WAIT_MS
#define OSCP_FOLLOW_WAIT_MS 15000
#endif
#ifndef OSCP_BACKGROUND_WAIT_MS
#define OSCP_BACKGROUND_WAIT_MS 1500
#endif

static int run_tool(size_t index, char *args, uint32_t size, sliver_output cb) {
    if (index >= sizeof(tools)/sizeof(tools[0])) return emit(cb, "ERROR: unknown tool\n");
    if (size > 4096) return emit(cb, "ERROR: arguments too long\n");
    char input[4097] = {0};
    if (args && size) memcpy(input, args, size);
    if (!ensure_staged(cb)) return 0;
    char binary[256], log_path[256], log_name[100];
    if (!join(binary, sizeof(binary), tools[index].file)) return emit(cb, "ERROR: tool path too long\n");
    snprintf(log_name, sizeof(log_name), "%s.log", tools[index].name);
    if (!join(log_path, sizeof(log_path), log_name)) return emit(cb, "ERROR: log path too long\n");

    /* A long scanner may outlive Sliver's default 60-second extension RPC.
     * Re-running the same command while it is active follows that process
     * instead of launching a duplicate scan. */
    if (tools[index].shell || index >= 4) {
        char state_name[100], state_path[256], state = 0;
        long recorded_pid = 0; unsigned long long recorded_start = 0, current_start = 0;
        snprintf(state_name, sizeof(state_name), "%s.state", tools[index].name);
        FILE *record = join(state_path, sizeof(state_path), state_name) ? fopen(state_path, "r") : NULL;
        int tracked = record && fscanf(record, "%ld %llu", &recorded_pid, &recorded_start) == 2;
        if (record) fclose(record);
        if (tracked && recorded_pid > 0 &&
            process_info((pid_t)recorded_pid, &current_start, &state) &&
            recorded_start && current_start == recorded_start && state != 'Z' && state != 'X') {
            struct timespec started, now;
            int clock_ok = clock_gettime(CLOCK_MONOTONIC, &started) == 0;
            int running = 1;
            for (;;) {
                if (!process_info((pid_t)recorded_pid, &current_start, &state) ||
                    current_start != recorded_start || state == 'Z' || state == 'X') {
                    running = 0;
                    break;
                }
                if (!clock_ok || clock_gettime(CLOCK_MONOTONIC, &now) < 0 ||
                    (now.tv_sec - started.tv_sec) * 1000LL +
                    (now.tv_nsec - started.tv_nsec) / 1000000LL >= OSCP_FOLLOW_WAIT_MS)
                    break;
                usleep(20000);
            }
            ui_started(index);
            return completed_tool(index,
                running ? "Existing scan still running; showing current output. Run the same command again to follow it."
                        : "Existing scan finished; showing captured output.", cb);
        }
    }

    if (!size && index == 1) { strcpy(input, "-i -p 0"); size = strlen(input); }
    if (!size && index == 5) {
        snprintf(input, sizeof(input), "dir:/ -o syft-json=%s/sbom.json -o syft-table", stage_dir);
        size = strlen(input);
    }
    if (!size && index == 6) {
        return emit(cb, "Grype needs an SBOM: oscp-grype -- sbom:/absolute/path/sbom.json\n"
            "Recommended: download Syft's SBOM and run grype sbom:FILE on Kali.\n"
            "Target Grype requires a vulnerability DB (network access or an imported DB).\n");
    }
    wordexp_t parsed = {0};
    if (!tools[index].ligolo && size && wordexp(input, &parsed, WRDE_NOCMD) != 0)
        return emit(cb, "ERROR: invalid tool arguments\n");
    if (tools[index].ligolo && (!size || strchr(input, ' ') || !strchr(input, ':')))
        return emit(cb, "ERROR: supply KALI_IP:PORT\n");
    pid_t pid = fork();
    if (pid < 0) { wordfree(&parsed); return emit(cb, "ERROR: cannot start tool\n"); }
    if (pid == 0) {
        setsid();
        int log = open(log_path, O_CREAT | O_TRUNC | O_WRONLY, 0600);
        int in = open("/dev/null", O_RDONLY);
        if (log < 0 || in < 0) _exit(126);
        dup2(log, STDOUT_FILENO); dup2(log, STDERR_FILENO); dup2(in, STDIN_FILENO);
        close(log); close(in);
        if (tools[index].ligolo) {
            execl(binary, binary, "-connect", input, "-ignore-cert", "-retry", (char *)NULL);
        } else {
            size_t extra = parsed.we_wordc;
            char **argv = (char **)calloc(extra + 4, sizeof(char *));
            if (!argv) _exit(125);
            size_t at = 0;
            if (index == 5) setenv("SYFT_CHECK_FOR_APP_UPDATE", "false", 1);
            if (tools[index].shell) argv[at++] = tools[index].shell == 2 ? "/bin/bash" : "/bin/sh";
            argv[at++] = binary;
            for (size_t i = 0; i < extra; i++) argv[at++] = parsed.we_wordv[i];
            argv[at] = NULL;
            execv(argv[0], argv);
        }
        perror("Tool execution failed");
        _exit(127);
    }
    wordfree(&parsed);
    char state_name[100], state_path[256];
    snprintf(state_name, sizeof(state_name), "%s.state", tools[index].name);
    if (join(state_path, sizeof(state_path), state_name)) {
        unsigned long long start = 0; char state = 0;
        process_info(pid, &start, &state);
        FILE *record = fopen(state_path, "w");
        if (record) { fprintf(record, "%ld %llu\n", (long)pid, start); fclose(record); }
    }
    ui_started(index);
    unsigned wait_ms = (tools[index].shell || index >= 4) ? OSCP_SCAN_WAIT_MS :
        tools[index].ligolo || !strcmp(tools[index].name, "oscp-pspy") ? OSCP_BACKGROUND_WAIT_MS : OSCP_TOOL_WAIT_MS;
    struct timespec started, now;
    int clock_ok = clock_gettime(CLOCK_MONOTONIC, &started) == 0;
    char result[256];
    for (;;) {
        int status = 0;
        pid_t waited = waitpid(pid, &status, WNOHANG);
        if (waited == pid) {
            if (WIFEXITED(status))
                snprintf(result, sizeof(result), "Process exited with code %d", WEXITSTATUS(status));
            else if (WIFSIGNALED(status))
                snprintf(result, sizeof(result), "Process terminated by signal %d", WTERMSIG(status));
            else snprintf(result, sizeof(result), "Process ended; status could not be classified. Log retained.");
            break;
        }
        if (waited < 0 && errno == EINTR) continue;
        if (waited < 0) {
            snprintf(result, sizeof(result), "Cannot confirm process completion (%s). Log retained.", strerror(errno));
            break;
        }
        if (!clock_ok || clock_gettime(CLOCK_MONOTONIC, &now) < 0 ||
            (now.tv_sec - started.tv_sec) * 1000LL + (now.tv_nsec - started.tv_nsec) / 1000000LL >= wait_ms) {
            snprintf(result, sizeof(result), "Scan still running; showing current output. Run the same command again to follow it; full log retained.");
            break;
        }
        usleep(20000);
    }
    return completed_tool(index, result, cb);
}

static void status_one(size_t index, char *message, size_t cap) {
    char log_name[100], state_name[100], log_path[256], state_path[256];
    snprintf(log_name, sizeof(log_name), "%s.log", tools[index].name);
    snprintf(state_name, sizeof(state_name), "%s.state", tools[index].name);
    if (!join(log_path, sizeof(log_path), log_name) || !join(state_path, sizeof(state_path), state_name))
        { snprintf(message, cap, "ERROR: status path too long\n"); return; }
    struct stat attrs;
    int has_log = stat(log_path, &attrs) == 0;
    unsigned long long bytes = has_log ? (unsigned long long)attrs.st_size : 0;
    const char *status = has_log ? "UNTRACKED" : "NOT_STARTED";
    long pid = 0;
    FILE *record = fopen(state_path, "r");
    if (record) {
        unsigned long long saved = 0;
        int valid = fscanf(record, "%ld %llu", &pid, &saved) == 2;
        fclose(record);
        if (valid && pid > 0) {
            unsigned long long current = 0; char state = 0;
            if (process_info((pid_t)pid, &current, &state) && saved && current == saved)
                status = (state == 'Z' || state == 'X') ? "FINISHED" : "RUNNING";
            else status = "FINISHED";
        } else status = "UNKNOWN";
    }
    snprintf(message, cap, "%s %-11s pid=%ld bytes=%llu log=%s\n",
             tools[index].name, status, pid, bytes, log_path);
}

static FILE *ui_open_log(size_t index) {
    char path[256], name[128];
    snprintf(name, sizeof(name), "%s.log", tools[index].name);
    if (!join(path, sizeof(path), name)) return NULL;
    return fopen(path, "rb");
}

static unsigned long long ui_log_time(size_t index) {
    char path[256], name[128]; struct stat attrs;
    snprintf(name, sizeof(name), "%s.log", tools[index].name);
    if (!join(path, sizeof(path), name) || stat(path, &attrs) < 0) return 0;
    return (unsigned long long)attrs.st_mtim.tv_sec * 1000000000ULL + attrs.st_mtim.tv_nsec;
}

static void ui_pause(void) { usleep(200000); }
static FILE *ui_open_versions(void) {
    char path[256];
    if (!join(path, sizeof(path), "tool-versions.json")) return NULL;
    return fopen(path, "rb");
}
#define UI_SEEK fseeko
#define UI_TELL ftello
#include "tool-ui.h"
static int completed_tool(size_t index, const char *result, sliver_output cb) {
    return ui_output((int)index, 4, 0, 1, 0, result, cb);
}
static int status_tool(char *args, uint32_t size, sliver_output cb) { return ui_dispatch(args, size, cb, 2); }
static int output_tool(char *args, uint32_t size, sliver_output cb) { return ui_dispatch(args, size, cb, 1); }
__attribute__((visibility("default"))) int OsCpTools(char *args, uint32_t size, sliver_output cb) { return ui_dispatch(args, size, cb, 0); }
__attribute__((visibility("default"))) int OsCpToolOutput(char *a, uint32_t s, sliver_output c) { return output_tool(a,s,c); }
__attribute__((visibility("default"))) int OsCpToolStatus(char *a, uint32_t s, sliver_output c) { return status_tool(a,s,c); }

#define EXPORT_TOOL(symbol, index) __attribute__((visibility("default"))) int symbol(char *a, uint32_t s, sliver_output c) { return run_tool(index,a,s,c); }
EXPORT_TOOL(OsCpLinPEAS, 0)
EXPORT_TOOL(OsCpLSE, 1)
EXPORT_TOOL(OsCpPspy, 2)
EXPORT_TOOL(OsCpLinuxLigolo, 3)
EXPORT_TOOL(OsCpLES, 4)
EXPORT_TOOL(OsCpSyft, 5)
EXPORT_TOOL(OsCpGrype, 6)
__attribute__((visibility("default"))) int OsCpLinuxOutput(char *a, uint32_t s, sliver_output c) { return output_tool(a,s,c); }
__attribute__((visibility("default"))) int OsCpLinuxStatus(char *a, uint32_t s, sliver_output c) { return status_tool(a,s,c); }

#endif /* !TOOLBOX_UPLOAD */
