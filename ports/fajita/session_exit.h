/* Return true once, only for a successfully reaped child with status zero. */
static int child_status(pid_t *child, const char *name) {
    if (*child <= 0)
        return 0;
    int status = 0;
    if (waitpid(*child, &status, WNOHANG) == *child) {
        *child = -1;
        say("EXIT %s=%d\n", name, WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status));
        return WIFEXITED(status) && WEXITSTATUS(status) == 0;
    }
    return 0;
}

/* Closing xbridge's socket can wake and terminate the peer before xbridge
 * itself becomes waitable. Collect both real statuses, in either order,
 * during the existing USB drain. No blocking wait or extra boot delay. */
static void poll_display_exit(void) {
    child_status(&bridge, "bridge");
#ifdef WITH_RETAIL_UI
    child_status(&screen_service, "screen-service");
#endif
}
