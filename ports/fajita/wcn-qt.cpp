// Use the retail Qt library and its own trust store. A successful
// handshake sends no HTTP request. Never ignore a peer verification error.
#include <QtCore/QCoreApplication>
#include <QtNetwork/QSslCertificate>
#include <QtNetwork/QSslError>
#include <QtNetwork/QSslSocket>
#include <unistd.h>

int main(int argc, char **argv) {
    alarm(14);
    if (getuid() != 1000 || argc != 2 || !argv[1][0] || argv[1][1] || argv[1][0] < '0' || argv[1][0] > '2')
        return 254;
    const int site = argv[1][0] - '0';
    QCoreApplication app(argc, argv);
    if (!QSslSocket::supportsSsl())
        return 253;
    // No certificate contents or host-dependent error strings leave Qt.
    if (!site) {
        const int count = QSslSocket::defaultCaCertificates().size();
        return count < 250 ? count : 250;
    }
    QSslSocket socket;
    socket.setPeerVerifyMode(QSslSocket::VerifyPeer);
    const QString host = QString::fromLatin1(site == 1 ? "www.apple.com" : "example.com");
    socket.connectToHostEncrypted(host, 443);
    const bool verified = socket.waitForEncrypted(10000);
    const QList<QSslError> errors = socket.sslErrors();
    if (!errors.isEmpty())
        return 64 + int(errors.first().error());
    if (!verified || !socket.isEncrypted())
        return 16 + int(socket.error());
    return socket.peerCertificate().isNull() ? 1 : 0;
}
