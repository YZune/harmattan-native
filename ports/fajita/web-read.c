/* One explicit HTTPS GET, from the unprivileged Qt client's anonymous
 * pipes. No URLs in argv, shared files, history, remote subresources,
 * automatic redirects, credentials or log output. */
#include <curl/curl.h>
#include <fcntl.h>
#include <stdio.h>
#include <unistd.h>
#include "reader.h"
#include "sysread.h"

#define TRUST "/xl/lib/ca-certificates.crt"
enum { INVALID = 2, OFFLINE, RESOLVE, TLS, TIMEOUT, TRANSFER, FORMAT, TOO_LARGE, REDIRECT };
struct response {
    char body[MAX_BODY];
    size_t used;
    int overflow;
};

static size_t receive_body(char *data, size_t size, size_t count, void *user) {
    struct response *r = user;
    if (!size || count > (MAX_BODY - r->used) / size) {
        r->overflow = 1;
        return 0;
    }
    size_t length = size * count;
    memcpy(r->body + r->used, data, length);
    r->used += length;
    return length;
}

static int valid_address(const char *address) {
    if (strncasecmp(address, "https://", 8) || !address[8] || address[8] == '/' ||
        strlen(address) > MAX_ADDRESS)
        return 0;
    for (const unsigned char *p = (const unsigned char *)address; *p; p++)
        if (*p <= 32 || *p == 127 || *p == '\\')
            return 0;
    CURLU *url = curl_url();
    char *host = NULL;
    int valid = url && !curl_url_set(url, CURLUPART_URL, address, CURLU_DISALLOW_USER) &&
                !curl_url_get(url, CURLUPART_HOST, &host, 0) && host && *host;
    curl_free(host);
    curl_url_cleanup(url);
    return valid;
}

static int fetch(CURL *client, const char *address, const char *trust, struct article *text) {
    static struct response r;
    r.used = r.overflow = 0;
    if (!valid_address(address))
        return INVALID;
    if (!client || curl_easy_setopt(client, CURLOPT_URL, address) ||
        curl_easy_setopt(client, CURLOPT_PROTOCOLS_STR, "https") ||
        curl_easy_setopt(client, CURLOPT_DISALLOW_USERNAME_IN_URL, 1L) ||
        curl_easy_setopt(client, CURLOPT_PROXY, "") ||
        curl_easy_setopt(client, CURLOPT_FOLLOWLOCATION, 0L) ||
        curl_easy_setopt(client, CURLOPT_CAINFO, trust) ||
        curl_easy_setopt(client, CURLOPT_SSL_VERIFYHOST, 2L) ||
        curl_easy_setopt(client, CURLOPT_SSL_VERIFYPEER, 1L) ||
        curl_easy_setopt(client, CURLOPT_USERAGENT, "Harmattan-Reader/1.0") ||
        curl_easy_setopt(client, CURLOPT_CONNECTTIMEOUT, 7L) ||
        curl_easy_setopt(client, CURLOPT_TIMEOUT, 15L) ||
        curl_easy_setopt(client, CURLOPT_NOSIGNAL, 1L) ||
        curl_easy_setopt(client, CURLOPT_IPRESOLVE, CURL_IPRESOLVE_V4) ||
        curl_easy_setopt(client, CURLOPT_ACCEPT_ENCODING, "gzip") ||
        curl_easy_setopt(client, CURLOPT_WRITEFUNCTION, receive_body) ||
        curl_easy_setopt(client, CURLOPT_WRITEDATA, &r) ||
        curl_easy_setopt(client, CURLOPT_MAXFILESIZE_LARGE, (curl_off_t)MAX_BODY))
        return TRANSFER;
    CURLcode rc = curl_easy_perform(client);
    if (rc == CURLE_COULDNT_RESOLVE_HOST)
        return RESOLVE;
    if (rc == CURLE_PEER_FAILED_VERIFICATION || rc == CURLE_SSL_CONNECT_ERROR ||
        rc == CURLE_SSL_CACERT_BADFILE)
        return TLS;
    if (rc == CURLE_OPERATION_TIMEDOUT)
        return TIMEOUT;
    if (r.overflow || rc == CURLE_FILESIZE_EXCEEDED)
        return TOO_LARGE;
    long code = 0;
    char *mime = NULL;
    if (rc || curl_easy_getinfo(client, CURLINFO_RESPONSE_CODE, &code) ||
        curl_easy_getinfo(client, CURLINFO_CONTENT_TYPE, &mime))
        return TRANSFER;
    if (code >= 300 && code < 400)
        return REDIRECT;
    if (code != 200)
        return TRANSFER;
    return render_article(text, r.body, r.used, page_type(mime)) ? 0 : FORMAT;
}

static int check(void) {
    const char sample[] = "<h1>6T</h1><script>ignored()</script><p>测试 &amp; text</p>";
    struct article text = {0};
    const curl_version_info_data *version = curl_version_info(CURLVERSION_NOW);
    return !version || !(version->features & CURL_VERSION_SSL) || access(TRUST, R_OK) ||
           !valid_address("https://example.invalid/") || valid_address("http://example.invalid/") ||
           !render_article(&text, sample, sizeof sample - 1, 1) || strcmp(text.bytes, "6T\n测试 & text");
}

int main(int argc, char **argv) {
    alarm(19);
    if (getuid() != 1000 || curl_global_init(CURL_GLOBAL_DEFAULT))
        return 1;
    if (argc == 2 && !strcmp(argv[1], "--check"))
        return check();
#ifdef WITH_ROM
    if (access("/run/clock-set", F_OK))
        return 11;
#endif
    char link[24], input[MAX_ADDRESS + 1];
#ifdef WITH_USB_NET
    const char *status = "/run/usb-online";
#else
    const char *status = "/run/wifi-state";
#endif
    if (argc != 1 || get(status, link, sizeof link) || strcmp(link, "connected"))
        return OFFLINE;
    size_t n = fread(input, 1, sizeof input, stdin);
    if (!n || n > MAX_ADDRESS || !feof(stdin) || memchr(input, 0, n))
        return INVALID;
    input[n] = 0;
    CURL *client = curl_easy_init();
    struct article text = {0};
    int rc = fetch(client, input, TRUST, &text);
    curl_easy_cleanup(client);
    curl_global_cleanup();
    if (!rc && fwrite(text.bytes, 1, text.used, stdout) != text.used)
        return TRANSFER;
    return rc;
}
