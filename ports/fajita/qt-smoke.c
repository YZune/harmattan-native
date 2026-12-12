/* Minimal ABI probe for the retail PR1.3 QtCore build. No window or bus. */
extern int printf(const char *, ...);
extern int fflush(void *);
extern int strcmp(const char *, const char *);
extern unsigned alarm(unsigned);
extern const char *gnu_get_libc_version(void);
extern int pthread_create(unsigned long *, const void *, void *(*)(void *), void *);
extern int pthread_join(unsigned long, void **);
extern const char *qt_version(void) __asm__("_Z8qVersionv");
extern void *thread_id(void) __asm__("_ZN7QThread15currentThreadIdEv");
extern void app_create(void *, int *, char **) __asm__("_ZN16QCoreApplicationC1ERiPPc");
extern void app_destroy(void *) __asm__("_ZN16QCoreApplicationD1Ev");
extern int app_exec(void) __asm__("_ZN16QCoreApplication4execEv");
extern void single_shot(int, void *, const char *) __asm__("_ZN6QTimer10singleShotEiP7QObjectPKc");
extern void time_start(void *) __asm__("_ZN5QTime5startEv");
extern int time_elapsed(const void *) __asm__("_ZNK5QTime7elapsedEv");
static _Alignas(16) unsigned char app[4096], timer[64];
static void *worker(void *parent) {
    void *id = thread_id();
    return (id && id != parent && !strcmp(qt_version(), "4.7.4")) ? parent : (void *)0;
}
int main(int argc, char **argv) {
    alarm(7);
    printf("retail libc=%s Qt=%s pointer=%u\n", gnu_get_libc_version(), qt_version(),
           (unsigned)sizeof(void *));
    fflush(0);
    if (sizeof(void *) != 4 || strcmp(gnu_get_libc_version(), "2.10.1") ||
        strcmp(qt_version(), "4.7.4"))
        return 11;
    if (argc == 2 && !strcmp(argv[1], "--version-only"))
        return 0;
    void *tid = thread_id(), *result = 0;
    unsigned long thread;
    if (!tid)
        return 12;
    int err = pthread_create(&thread, 0, worker, tid);
    if (err) {
        printf("pthread_create error=%d\n", err);
        return 13;
    }
    err = pthread_join(thread, &result);
    if (err || result != tid) {
        printf("pthread_join error=%d\n", err);
        return 14;
    }
    printf("thread=ok\n");
    fflush(0);
    app_create(app, &argc, argv);
    time_start(timer);
    single_shot(120, app, "1quit()");
    int rc = app_exec(), elapsed = time_elapsed(timer);
    printf("qt_event_loop rc=%d elapsed_ms=%d\n", rc, elapsed);
    fflush(0);
    app_destroy(app);
    if (rc || elapsed < 90 || elapsed > 5000)
        return 15;
    printf("HARMATTAN_QTCORE_OK\n");
    return 0;
}
