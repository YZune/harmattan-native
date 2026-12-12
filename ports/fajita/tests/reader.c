/* Host-only. Exercise the same decoder and HTTPS settings as the phone. */
#define main phone_main
#include "../web-read.c"
#undef main
#include <assert.h>

static void unit(void) {
    assert(valid_address("https://example.invalid/hello?a=b&c=d"));
    assert(valid_address("HTTPS://example.invalid:8080/path"));
    const char *bad[] = {"https://", "https:///foo", "file:///etc/hosts", "http://example.invalid/",
                         "https://a:b@example.invalid", "https://@example.invalid",
                         "https://a b", "https://a\\b", "https://a\r\nb", "data:text/html,hi", NULL};
    for (int i = 0; bad[i]; ++i)
        assert(!valid_address(bad[i]));
    assert(page_type("Text/HTML; charset=UTF-8") == 1 && page_type("text/plain") == 2);
    assert(!page_type(NULL) && !page_type("text/htmlx") && !page_type("image/jpeg"));
    struct response r = {0};
    assert(receive_body("ok", 1, 2, &r) == 2);
    assert(!receive_body("x", 2, (size_t)-1, &r) && r.overflow && r.used == 2);
    struct article a = {0};
    char html[] = "<title>示例</title><style>skip</style><p>A&nbsp;B &amp; <b>你好</b>!</p>"
                  "<p hidden>skip</p><script>skip()</script><iframe>skip</iframe>"
                  "<img src='file:///tmp/no'><form><textarea>skip</textarea></form><div>last</div>";
    assert(render_article(&a, html, sizeof html-1, 1));
    assert(!strcmp(a.bytes, "示例\nA\xc2\xa0" "B & 你好!\nlast"));
    memset(&a, 0, sizeof a);
    assert(!render_article(&a, "a\0b", 3, 2));
    assert(!render_article(&a, "\xff\xff", 2, 2));
    assert(!render_article(&a, "x", MAX_BODY+1, 1));
    memset(&a, 0, sizeof a);
    char long_page[MAX_TEXT+2];
    memset(long_page, 'a', sizeof long_page);
    memcpy(long_page+MAX_TEXT-1, "你", 3);
    assert(render_article(&a, long_page, sizeof long_page, 2));
    assert(a.used == MAX_TEXT-1 && xmlCheckUTF8(BAD_CAST a.bytes));
}

int main(int argc, char **argv) {
    assert(!curl_global_init(CURL_GLOBAL_DEFAULT));
    if (argc == 1) {
        unit();
        return 0;
    }
    assert(argc == 3 && !strncmp(argv[1], "https://127.0.0.1:", 18));
    CURL *c = curl_easy_init();
    struct article out = {0};
    int status = fetch(c, argv[1], argv[2], &out);
    if (!status)
        puts(out.bytes);
    curl_easy_cleanup(c);
    curl_global_cleanup();
    return status;
}
