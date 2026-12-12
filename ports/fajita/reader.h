/* Convert a bounded in-memory response to inert UTF-8 for Qt 4. Never
 * send remote markup, images, styles or resource URLs to the old toolkit. */
#include <libxml/HTMLparser.h>
#include <libxml/tree.h>
#include <libxml/xmlstring.h>
#include <string.h>
#include <strings.h>

enum { MAX_BODY = 512 * 1024, MAX_TEXT = 64 * 1024, MAX_ADDRESS = 1024 };
struct article {
    char bytes[MAX_TEXT + 1];
    size_t used;
    int separator;
};

static int page_type(const char *mime) {
    if (!mime)
        return 0;
    size_t n = strcspn(mime, "; \t");
    if (n == 9 && !strncasecmp(mime, "text/html", n))
        return 1;
    if (n == 10 && !strncasecmp(mime, "text/plain", n))
        return 2;
    return 0;
}

static void emit_text(struct article *out, const xmlChar *text, int plain) {
    while (text && *text && out->used < MAX_TEXT) {
        unsigned char c = *text++;
        if (c <= 32 || c == 127) {
            if (plain && c == '\n')
                out->separator = '\n';
            else if (!out->separator)
                out->separator = ' ';
            continue;
        }
        if (out->separator && out->used)
            out->bytes[out->used++] = out->separator;
        out->separator = 0;
        if (out->used < MAX_TEXT)
            out->bytes[out->used++] = c;
    }
}

static int tag(const xmlNode *node, const char *const names[]) {
    for (int i = 0; names[i]; ++i)
        if (!xmlStrcasecmp(node->name, BAD_CAST names[i]))
            return 1;
    return 0;
}

static void extract_text(struct article *out, const xmlNode *node, unsigned depth) {
    static const char *const skip[] = {"script", "style", "iframe", "object", "template", "svg",
                                       "canvas", "input", "textarea", "select", "button", NULL};
    static const char *const blocks[] = {"title", "body", "p", "div", "br", "hr", "li", "tr", "pre",
                                         "h1", "h2", "h3", "h4", "h5", "h6", "article", "section",
                                         "header", "footer", "blockquote", "figcaption", NULL};
    if (depth > 96)
        return;
    for (; node && out->used < MAX_TEXT; node = node->next) {
        if (node->type == XML_TEXT_NODE) {
            emit_text(out, node->content, 0);
        } else if (node->type == XML_ELEMENT_NODE && !tag(node, skip) &&
                   !xmlHasProp(node, BAD_CAST "hidden")) {
            int block = tag(node, blocks);
            if (block)
                out->separator = '\n';
            extract_text(out, node->children, depth+1);
            if (block)
                out->separator = '\n';
            else if (!out->separator && !xmlStrcasecmp(node->name, BAD_CAST "td"))
                out->separator = ' ';
        }
    }
}

static int render_article(struct article *out, const char *body, size_t length, int type) {
    if (!length || length > MAX_BODY || memchr(body, 0, length))
        return 0;
    if (type == 1) {
        htmlDocPtr doc = htmlReadMemory(body, (int)length, NULL, "UTF-8",
                                        HTML_PARSE_NONET | HTML_PARSE_NOERROR | HTML_PARSE_NOWARNING |
                                        HTML_PARSE_NODEFDTD | HTML_PARSE_COMPACT);
        if (!doc)
            return 0;
        extract_text(out, xmlDocGetRootElement(doc), 0);
        xmlFreeDoc(doc);
    } else if (type == 2) {
        /* Plain input is not necessarily NUL-terminated on the wire. */
        xmlChar *text = xmlStrndup(BAD_CAST body, (int)length);
        if (!text)
            return 0;
        emit_text(out, text, 1);
        xmlFree(text);
    } else {
        return 0;
    }
    /* Do not split a code point at the output budget. */
    for (unsigned retry = 0; retry <= 3 && out->used; ++retry) {
        out->bytes[out->used] = 0;
        if (xmlCheckUTF8(BAD_CAST out->bytes))
            return 1;
        if (out->used + retry != MAX_TEXT)
            return 0;
        --out->used;
    }
    return 0;
}
