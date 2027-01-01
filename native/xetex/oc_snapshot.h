/* Process-local checkpoints for the offline single-pass driver. The parent
 * never resumes TeX. A private fork inherits the Rust I/O buffers, TeX's
 * live stack, fonts, XDV and SyncTeX streams at the same instruction. No
 * pointers or serialized VM images are accepted from the paper or disk. */
#if defined(__APPLE__) || defined(__linux__)
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <unistd.h>
#include <sys/wait.h>
#include <sys/resource.h>
#ifdef __APPLE__
#include <pthread.h>
#else
#include <dirent.h>
#endif

static int oc_reply = -1;
static const char *oc_next;
static int oc_level;

static int oc_single_thread(void)
{
#ifdef __APPLE__
    return !pthread_is_threaded_np();
#else
    DIR *tasks = opendir("/proc/self/task");
    if (!tasks)
        return 0;
    struct dirent *task;
    int count = 0;
    errno = 0;
    while ((task = readdir(tasks)) != NULL)
        if (task->d_name[0] != '.')
            ++count;
    int ok = count == 1 && errno == 0;
    closedir(tasks);
    return ok;
#endif
}

static void oc_notify(char event)
{
    ssize_t n;
    do {
        n = write(oc_reply, &event, 1);
    } while (n < 0 && errno == EINTR);
    if (n != 1)
        _exit(98);
}

/* A switch back to an early chapter can overtake speculative read-ahead.
 * Until N is acknowledged, X is the only legal command. Complete the
 * outstanding F handshake before the parent answers X with S. */
static void oc_maybe_rewind(void)
{
    if (!oc_level || oc_reply < 0)
        return;
    struct pollfd pipe = { STDIN_FILENO, POLLIN, 0 };
    if (poll(&pipe, 1, 0) > 0) {
        char op;
        if (read(STDIN_FILENO, &op, 1) != 1 || op != 'X')
            _exit(98);
        oc_notify('N');
        _exit(97);
    }
}

/* A fork shares kernel file offsets. Record only read-only seekable
 * inputs. The driver buffers its outputs in memory until the pass ends. */
static void oc_checkpoint(void)
{
    if (oc_reply < 0)
        return;
    if (!oc_single_thread() || history >= HISTORY_ERROR_ISSUED)
        _exit(98);
    off_t offsets[256];
    for (int fd = 3; fd < 256; ++fd) {
        offsets[fd] = -1;
        if (fd == oc_reply)
            continue;
        int flags = fcntl(fd, F_GETFL);
        if (flags < 0 && errno == EBADF)
            continue;
        if (flags < 0 || (flags & O_ACCMODE) != O_RDONLY ||
            (offsets[fd] = lseek(fd, 0, SEEK_CUR)) < 0)
            _exit(98);
    }

    for (;;) {
        oc_notify(oc_level ? 'N' : 'S');
        char op;
        ssize_t n;
        do {
            n = read(STDIN_FILENO, &op, 1);
        } while (n < 0 && errno == EINTR);
        if (n != 1)
            _exit(98);
        if (op == 'X' && oc_level)
            _exit(97);
        int descend = op == 'F' && !oc_level && oc_next && *oc_next;
        if (!descend && op != 'G')
            _exit(98);
        /* oc_page writes one uint64_t for every physical page. Discard
         * the previous child's suffix just before starting its successor. */
        if (total_pages && truncate(oc_trace, (off_t)total_pages * 8) < 0)
            _exit(98);
        if (!oc_single_thread())
            _exit(98);
        pid_t pid = fork();
        if (pid < 0)
            _exit(98);
        if (!pid) {
            if (descend) {
                oc_focus = oc_next;
                oc_level = 1;
            } else {
                oc_focus = NULL;
                close(oc_reply);
                oc_reply = -1;
            }
            return;
        }
        int status;
        pid_t reaped;
        do {
            reaped = waitpid(pid, &status, 0);
        } while (reaped < 0 && errno == EINTR);
        if (reaped != pid || !WIFEXITED(status) ||
            WEXITSTATUS(status) != (descend ? 97 : 0))
            _exit(98);
        for (int fd = 3; fd < 256; ++fd)
            if (offsets[fd] >= 0 && lseek(fd, offsets[fd], SEEK_SET) != offsets[fd])
                _exit(98);
        /* S/N after a G is also the successful completion notification. */
    }
}

static void oc_snapshot_init(void)
{
    const char *value = getenv("OC_XETEX_SNAPSHOT_V1");
    if (oc_focus && value && !in_initex_mode) {
        int fd = atoi(value);
        if (fd < 3 || fd >= 256)
            _exit(98);
        /* Popen closes inherited files except the reply pipe. Bound
         * subsequently opened engine inputs to the offset table above. */
        struct rlimit limit;
        if (getrlimit(RLIMIT_NOFILE, &limit) < 0)
            _exit(98);
        if (limit.rlim_cur > 256) {
            limit.rlim_cur = 256;
            if (setrlimit(RLIMIT_NOFILE, &limit) < 0)
                _exit(98);
        }
        oc_reply = fd;
        oc_next = getenv("OC_XETEX_NEXT_V1");
    }
}
#else
static int oc_reply = -1;
static void oc_checkpoint(void) {}
static void oc_maybe_rewind(void) {}
static void oc_snapshot_init(void) {}
#endif
