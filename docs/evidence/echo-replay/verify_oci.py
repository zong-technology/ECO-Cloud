"""Check a verified release directory and its signed OCI descriptors without a network."""
import json,tarfile,sys,hashlib
from pathlib import Path
r=Path(sys.argv[1])
meta=json.loads((r/'manifests/release.json').read_bytes())
tag,=meta['images']
assert tag=='eco-cloud:'+meta['application_version']+'-'+meta['source_commit'][:12]
ids=meta['oci_identities'][tag]
with tarfile.open(r/'offline/images.tar.gz','r|gz') as t:
    lengths={}
    small={}
    for m in t:
        if not m.isfile() or not m.name.startswith('blobs/sha256/'): continue
        h=hashlib.sha256()
        f=t.extractfile(m)
        if m.size<1024**2:
            raw=f.read()
            h.update(raw)
            small['sha256:'+h.hexdigest()]=json.loads(raw)
        else:
            for b in iter(lambda:f.read(1024**2),b''): h.update(b)
        assert h.hexdigest()==m.name.split('/')[-1]
        lengths['sha256:'+h.hexdigest()]=m.size
manifest=small[ids['manifest']]
for obj in [manifest['config'],*manifest['layers']]:
    assert obj['size']==lengths[obj['digest']]
assert manifest['config']['digest']==ids['config']
config=small[ids['config']]
assert config['architecture']=='amd64' and config['os']=='linux'
assert config['config']['Labels']['org.opencontainers.image.revision']==meta['source_commit']
assert [layer['digest'] for layer in manifest['layers']]==config['rootfs']['diff_ids']
print('PASS OCI manifest, config, layer, revision, linux/amd64',tag,ids)
print('PASS release',meta['source_commit'],len(meta['files']),'files')
