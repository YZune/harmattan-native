"""Deterministic local documents for the isolated PR1.3 Office replay."""
from datetime import datetime
import re

import probe_groups
from image import require, sha


def document():
    """A single text paragraph for the original Words importer."""
    from io import BytesIO
    from zipfile import ZipFile, ZipInfo
    data = BytesIO()
    mime = 'application/vnd.oasis.opendocument.text'
    root = 'urn:oasis:names:tc:opendocument:xmlns:'
    with ZipFile(data, 'w') as out:
        out.writestr(ZipInfo('mimetype'), mime)
        out.writestr(ZipInfo('content.xml'),
                     f'<office:document-content xmlns:office="{root}office:1.0" xmlns:text="{root}text:1.0" '
                     'office:version="1.2"><office:body><office:text><text:p>Reading a document on the phone.</text:p>'
                     '</office:text></office:body></office:document-content>')
        out.writestr(ZipInfo('META-INF/manifest.xml'),
                     f'<manifest:manifest xmlns:manifest="{root}manifest:1.0" manifest:version="1.2">'
                     f'<manifest:file-entry manifest:full-path="/" manifest:media-type="{mime}"/>'
                     '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
                     '</manifest:manifest>')
    return data.getvalue()


def paper():
    """One local PDF page, with no links or external resources."""
    stream = b'BT /F1 24 Tf 24 336 Td (Offline PDF) Tj ET\n'
    objects = [b'/Type /Catalog /Pages 2 0 R', b'/Type /Pages /Kids [3 0 R] /Count 1',
               b'/Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] /Contents 4 0 R '
               b'/Resources << /Font << /F1 5 0 R >> >>',
               b'/Length %d >>\nstream\n' % len(stream) + stream + b'endstream',
               b'/Type /Font /Subtype /Type1 /BaseFont /Helvetica']
    # PR1.3 Poppler scans a full KiB for the cross-reference table.
    data = b'%PDF-1.4\n' + b'% Offline Office replay\n' * 32
    xref = b'xref\n0 6\n0000000000 65535 f \n'
    for i, obj in enumerate(objects, 1):
        xref += b'%010d 00000 n \n' % len(data)
        data += b'%d 0 obj\n<< ' % i + obj + (b'' if i == 4 else b' >>') + b'\nendobj\n'
    return data + xref + b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % len(data)


def samples():
    return {'etc/Alpha.odt': document(), 'etc/Beta.pdf': paper()}


def verify(tree, meta, late):
    enabled = 'office' in probe_groups.members(meta.get('probe'))
    for name, data in samples().items():
        require(name not in late and name not in meta['sources'] and
                (name in tree.rows) == (('/'+name).encode() in tree.resolve('init')) == enabled and
                (not enabled or tree.resolve(name) == data), 'wrong Office sample '+name)
    init, bridge = tree.resolve('init'), tree.resolve('bin/xbridge')
    require((b'WM office=' in bridge) == (b'/run/office-view' in bridge) == (b'/run/office-view' in init) ==
            (b'PR1.3 Office index' in init) == (b'/home/user/MyDocs/Documents' in init) == enabled,
            'wrong Office inspection')


def check_flow(text, pages, when):
    labels = re.findall(r'^\[(\w+)\] PR1\.3 (Office|viewer) (\w+) rc=(\d+)$', text, re.M)
    expected = [('Office', 'owner'), ('Office', 'index')] + [('viewer', 'owner'), ('Office', 'view')]*2
    require(labels == [('OK', label, job, '0') for label, job in expected], 'incomplete Office inspection')
    pids = re.findall(r'^\[OK\] PR1\.3 (?:Office|viewer) owner rc=0\n([1-9]\d*)\n\n', text, re.M)
    require(len(pids) == len(set(pids)) == 3, 'missing Office service or reused viewer')
    front, pdf, words = pids
    roles = dict(Office=front, OfficeTracker=front, PdfViewer=pdf, OfficePdf=pdf,
                 WordsViewer=words, OfficeWords=words)
    for role, pid in roles.items():
        require(int(pid) > 1 and re.findall(rf'^OWNER {role} (.*)$', text, re.M) ==
                [f'pid={pid} uid=1000 gid=1000'], 'wrong Office owner '+role)
    require(re.findall(r'^WM office=(.*)$', text, re.M) ==
            [f'documents pid={front}', f'first_doc pid={pdf}', f'first_list pid={front}',
             f'second_doc pid={words}', f'office_return pid={front}'], 'wrong Office window')
    reports = re.findall(r'^\[OK\] PR1\.3 Office (?:index|view) rc=0\nResults:\n((?:  [^\n]+\n)+)\n', text, re.M)
    require(len(reports) == 3, 'missing document index')
    # The two processes flush independently, so anchor the store reads
    # between list captures, not to the delivery time of the viewer frame.
    index = text.index('[OK] PR1.3 Office index')
    reads = [m.start() for m in re.finditer(r'^\[OK\] PR1\.3 Office view ', text, re.M)]
    require(text.index('WM office=documents ') < index < reads[0] < text.index('WM office=first_list ')
            < reads[1] < text.index('WM office=office_return '), 'Office query outside the interaction')
    ids = {}
    times = []
    for report in reports:
        lines = report.splitlines()
        require(len(lines) == 2, 'wrong document count')
        times.append([])
        for line, doc in zip(lines, ('Alpha.odt, application/vnd.oasis.opendocument.text', 'Beta.pdf, application/pdf')):
            row = re.fullmatch(r'  ([1-9]\d*), '+re.escape(doc)+r', (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)', line)
            require(row and ids.setdefault(doc, row[1]) == row[1], 'changed document or missing MIME type')
            times[-1].append(datetime.fromisoformat(row[2]))
    initial, first, second = times
    require(len(set(ids.values())) == 2 and first[0] == initial[0] and first[1] > initial[1]
            and second[1] == first[1] and second[0] > max(first), 'incorrect Tracker last access')
    check_pages(pages, when, times)
    return dict(documents=2, viewers=2, recent=['Alpha.odt', 'Beta.pdf'])


def warm_raises(text):
    """Match the two single-instance raises to the original front page."""
    # The -s path contacts an idle booster without consuming it. Prove
    # the same list process and window returned before counting a raise.
    pages = re.findall(r'^UI_TEST image=\d+ label=(documents|first_list|office_return) '
                       r'front=office-tools window=([1-9a-f][0-9a-f]*) ', text, re.M)
    owners = re.findall(r'^WM office=documents pid=([1-9]\d*)$', text, re.M)
    require([key for key, _ in pages] == ['documents', 'first_list', 'office_return'] and
            len({w for _, w in pages}) == len(owners) == 1, 'Office list was not raised')
    window = pages[0][1]
    warm = set()
    for home, label in (('pdf_home', 'first_list'), ('office_home', 'office_return')):
        start = f'label={home} front=home '
        end = f'WM office={label} pid={owners[0]}\n'
        require(text.count(start) == text.count(end) == 1 and text.index(start) < text.index(end),
                'wrong Office raise order')
        interval = text.split(start)[1].split(end)[0]
        events = re.findall(r'^(?:BOOST |FRONT |WM office=).*$', interval, re.M)
        peer = len(events) == 2 and re.fullmatch(r'BOOST invoker=([1-9]\d*) pid=[1-9]\d*', events[0])
        require(peer and events[1] == 'FRONT office-tools id='+window,
                'unverified single-instance Office raise')
        warm.add(int(peer[1]))
    require(len(warm) == 2, 'reused Office invoker')
    return warm


# The viewer covers the status bar. Match its whole page, including the
# rendered text. The front page keeps the live clock above its title.
PAGES = {
    'documents': '6a0e937514ac9921788dda236bd8f181c4816ebcffacbe3d0d25967252216903',
    # The original DejaVuSans.ttf restored for the Accounts catalog also
    # changed fontconfig fallback for this PDF's non-embedded Helvetica.
    'first_doc': '2feff4fb725df50a064d121057b6ec9d94da4d5841a26c3982b9330d7aab02f8',
    'first_list': '6a0e937514ac9921788dda236bd8f181c4816ebcffacbe3d0d25967252216903',
    'second_doc': '6565e33583b6c8a18f72ee9ad94fe3ff49a189695301e637e5249461c679c45f',
    'office_return': '7f4795e78ee48f34e6e2c40bf3b43c253fefabf13bdafcd2bc09580f48298260',
}


# PR1.3 groups these files by their Tracker UTC date. Between Shanghai
# midnight and 08:00 the same list bears the heading "Yesterday". Keep
# the full list, including the heading and the order, in each reference.
YESTERDAY = {
    'documents': '0de8646dc678324e5f78cba2e3a9ab5518740bedf37b8fd83a3e9e5d63a82510',
    'first_list': '0de8646dc678324e5f78cba2e3a9ab5518740bedf37b8fd83a3e9e5d63a82510',
    'office_return': '35d7044f1130e2b1255115b3c980ace79f88650f9c742e79c37ccf4fd6e4ed94',
}


def page_digest(key, rgb):
    require(len(rgb) == 480*854*3 and key in PAGES, 'wrong Office capture '+key)
    return sha(rgb if key.endswith('_doc') else rgb[36*1440:])


def check_pages(pages, when, times):
    require(type(when) is int and 1325376000 <= when <= 2147480000, 'missing Office session time')
    require(pages.keys() == PAGES.keys(), 'incomplete Office pages')
    expected = PAGES.copy()
    for key, pair in zip(('documents', 'first_list', 'office_return'), times, strict=True):
        # Both accesses must belong to this RAM session. Allow 60 s for
        # startup and 150 s for the replay. Reject a split date group.
        stamps = [int(dt.timestamp()) for dt in pair]
        require(all(when <= t <= when+210 for t in stamps), 'Office access outside session')
        day = (max(stamps) + 8*3600) // 86400
        dates = {t // 86400 for t in stamps}
        require(len(dates) == 1, 'mixed Office document dates')
        if dates == {day-1}:
            expected[key] = YESTERDAY[key]
    for key, digest in expected.items():
        require(pages[key] == digest, 'wrong Office page '+key)
