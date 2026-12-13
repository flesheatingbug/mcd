"""Build latest.json (the update manifest) from the release-<platform> artifacts.

usage: manifest.py DIST VERSION TAG OWNER/REPO
Each DIST/release-<platform>/platform.json names its file; extra keys are copied as they are."""
import hashlib
import json
import os
import sys
import time

dist, version, tag, repo = sys.argv[1:5]
out = {'version': version, 'tag': tag, 'date': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
       'notes': 'https://github.com/%s/releases/tag/%s' % (repo, tag), 'platforms': {}}
for d in sorted(os.listdir(dist)):
    p = os.path.join(dist, d, 'platform.json')
    if not os.path.exists(p):
        continue
    with open(p) as f:
        meta = json.load(f)
    path = os.path.join(dist, d, meta['file'])
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    plat = meta.pop('platform')
    meta.update(url='https://github.com/%s/releases/download/%s/%s' % (repo, tag, meta['file']),
                sha256=h.hexdigest(), size=os.path.getsize(path))
    out['platforms'][plat] = meta
json.dump(out, sys.stdout, indent=2)
print()
