import hashlib, os, sys
snap, lstree = sys.argv[1], sys.argv[2]
mism = 0; n = 0
for line in open(lstree, encoding='utf-8'):
    meta, p = line.rstrip('\n').split('\t', 1)
    mode, typ, sha = meta.split()
    if typ != 'blob': continue
    n += 1
    fp = os.path.join(snap, p)
    if mode == '120000':
        data = os.readlink(fp).encode()
    else:
        data = open(fp, 'rb').read()
    h = hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()
    if h != sha:
        mism += 1; print('MISMATCH', p)
print(f'blobs={n} mismatches={mism}')
