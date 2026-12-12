/* A single manually opened page, in memory. Keep both the request and the
 * text in the user's process. The hardware service has no URL interface. */
#include <QProcess>
#include <QTextLayout>

class Reader {
    QProcess client;
    QStringList lines;
    int first;
    bool waiting;
    enum { Rows = 17 };

    static QString error(int rc) {
        switch (rc) {
        case 2: return label("Enter an HTTPS address", "请输入 HTTPS 网址");
#ifdef WITH_USB_NET
        case 3: return label("Connect over USB first", "请先连接 USB 网络");
#else
        case 3: return label("Connect to Wi-Fi first", "请先连接 Wi-Fi");
#endif
        case 4: return label("DNS lookup failed", "无法解析域名");
        case 5: return label("TLS or certificate error", "TLS 连接或证书验证失败");
        case 6: return label("Request timed out", "请求超时");
        case 8: return label("No readable text", "没有可显示的文本");
        case 9: return label("Page exceeds 512 KiB", "网页超过 512 KiB");
        case 11: return label("Confirm the device clock first", "请先确认系统时间");
        case 10: return label("Redirect blocked. Enter final URL.", "已拦截重定向，请输入最终网址");
        default: return label("Could not open page", "无法打开网页");
        }
    }

    void layout(QString content) {
        lines.clear();
        first = 0;
        for (int i = 0; i < content.size(); ++i)
            if (content.at(i).category() == QChar::Other_Format)
                content[i] = QChar(0xfffd);
        QStringList paragraphs = content.split(QLatin1Char('\n'), QString::SkipEmptyParts);
        for (int i = 0; i < paragraphs.size(); ++i) {
            const QString &paragraph = paragraphs.at(i);
            QTextLayout block(paragraph, font());
            QTextOption options;
            options.setWrapMode(QTextOption::WrapAtWordBoundaryOrAnywhere);
            block.setTextOption(options);
            block.beginLayout();
            for (;;) {
                QTextLine row = block.createLine();
                if (!row.isValid())
                    break;
                row.setLineWidth(426);
                lines << paragraph.mid(row.textStart(), row.textLength());
            }
            block.endLayout();
        }
    }

public:
    Reader() : first(0), waiting(false) {}
    static QFont font() {
        QFont f("sans-serif");
        f.setPixelSize(23);
        return f;
    }
    QString address;
    QString message;
    bool loading() const { return waiting; }
    int page() const { return 1 + first / Rows; }
    int pages() const { return (lines.size() + Rows - 1) / Rows; }

    void move(int by) {
        int target = first + by * Rows;
        if (target >= 0 && target < lines.size())
            first = target;
    }

    void draw(QPainter &p) const {
        p.setFont(font());
        p.setPen(QColor(25, 38, 47));
        for (int i = 0; i < Rows && first + i < lines.size(); i++)
            p.drawText(QRect(27, 169 + 30*i, 430, 30), Qt::AlignVCenter | Qt::TextSingleLine,
                       lines.at(first + i));
    }

    void clear() {
        if (client.state() != QProcess::NotRunning)
            client.kill();
        waiting = false;
        address.clear();
        message.clear();
        lines.clear();
        first = 0;
    }

    void open(QString url) {
        clear();
        address = url.trimmed();
        if (!address.contains("://"))
            address.prepend("https://");
        QByteArray data = address.toUtf8();
        if (data.size() > 1024 || !address.startsWith("https://", Qt::CaseInsensitive)) {
            message = error(2);
            return;
        }
        if (client.state() != QProcess::NotRunning) {
            message = error(1);
            return;
        }
        client.readAllStandardOutput();
        client.readAllStandardError();
        client.start("/bin/web-read", QStringList());
        waiting = client.write(data) == data.size();
        client.closeWriteChannel();
        message = waiting ? label("Opening…", "正在打开…") : error(1);
    }

    bool poll() {
        if (!waiting || client.state() != QProcess::NotRunning)
            return false;
        waiting = false;
        int rc = client.exitStatus() == QProcess::NormalExit ? client.exitCode() : 1;
        QByteArray data = client.readAllStandardOutput();
        if (!rc && data.size() > 0 && data.size() <= 65536)
            layout(QString::fromUtf8(data.constData(), data.size()));
        message = lines.isEmpty() ? error(rc) : QString();
        return true;
    }

    bool check() {
        layout(QString::fromUtf8("6T\nHello & 你好"));
        if (lines.size() != 2 || pages() != 1)
            return false;
        client.start("/bin/web-read", QStringList() << "--check");
        return client.waitForFinished(4000) && client.exitStatus() == QProcess::NormalExit &&
               client.exitCode() == 0 && client.readAllStandardOutput().isEmpty();
    }
};
