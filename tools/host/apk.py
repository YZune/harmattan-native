"""Read only the payload of a digest-checked APK v2 package."""
import io
import tarfile
import zlib

from .checks import require, sha


def payload(path, lock):
    raw = path.read_bytes()
    require(sha(raw) == lock['sha256'], f'unexpected package checksum for {path.name}')
    # APK v2 has separate gzip streams for the signature, metadata and payload.
    for _ in range(2):
        stream = zlib.decompressobj(31)
        stream.decompress(raw)
        require(stream.eof and stream.unused_data, 'invalid package ' + path.name)
        raw = stream.unused_data
    return tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz')
