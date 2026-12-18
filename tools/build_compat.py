"""Read-only build checks and recoverable installation of staged files."""
import hashlib
import json
import pathlib
import re
import shutil
import tempfile
from contextlib import contextmanager
from mod_store import cache_dir

METADATA_IDENTITY = '6e3ac675f6ff2b79fe71627771504b800e25ce07fa0e435d1ae6881593f0e141'
EXE = 'Happy Wheels.exe'
ARCHIVE = 'resources/app.asar'
ORIGINALS = {EXE: EXE+'.original', ARCHIVE: 'resources/app.original.asar'}
OUTPUTS = ['mods', 'resources/mod-runtime/asset-override.js',
           'resources/webroot/js/hw-mod-boot.js', *ORIGINALS.values(),
           ARCHIVE, EXE, 'install.json', 'Play Happy Wheels Mods.vbs']


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def metadata_identity(exe, archive, files, version):
    """Pin all executable content except the precise packaging metadata."""
    import struct
    header=archive[16:16+struct.unpack_from('<I',archive,12)[0]]
    marker=hashlib.sha256(header).hexdigest().encode()
    if exe.count(marker)!=1 or set(files)!={'electron/out/main.js','electron/out/preload.js','package.json'}:
        return None
    # Require the same archive layout and unpacked native module declarations.
    tree=json.loads(header)
    for key in files:
        entry=tree
        for part in key.split('/'): entry=entry['files'][part]
        for field in ('offset','size','integrity'): entry.pop(field,None)
    values=[exe.replace(marker,b'<archive>'), json.dumps(tree,sort_keys=True).encode()]
    for key in sorted(files):
        blob=files[key]
        if key!='electron/out/preload.js':
            blob=blob.replace(version.encode(),b'<release>')
        values.append(blob)
    return hashlib.sha256(b''.join(hashlib.sha256(v).digest() for v in values)).hexdigest()


def inspect_build(game):
    from packager import unpack_asar, project_root, GAME_VERSION
    root = project_root()
    base = root/'tools/game-manifest.json'
    manifest = json.loads((base if base.exists() else root/base.name).read_text())
    installed = unpack_asar((game/ARCHIVE).read_bytes())
    patched = b'hw-mod-loader' in installed.get('electron/out/main.js', b'')
    sources = {key: game/(ORIGINALS.get(key,key) if patched else key) for key in manifest}
    missing = [key for key,path in sources.items() if not path.is_file()]
    if missing:
        raise ValueError('Missing game file or backup: '+missing[0])
    files = unpack_asar(sources[ARCHIVE].read_bytes())
    version = json.loads(files['package.json'])['version']
    if not re.fullmatch(r'[0-9]+(?:\.[0-9]+){1,4}',version):
        raise ValueError('Unknown game version format')
    actual = {key:digest(path) for key,path in sources.items()}
    differences={key for key in actual if actual[key]!=manifest[key]}
    if differences and differences<={EXE,ARCHIVE} and version!=GAME_VERSION:
        identity=metadata_identity(sources[EXE].read_bytes(),sources[ARCHIVE].read_bytes(),files,version)
        if identity and identity==METADATA_IDENTITY:
            return dict(version=version,patched=patched,sources=sources,hashes=actual,mods=None)
    profile = cache_dir()/'compatibility.json'
    profiles = []
    if profile.is_file():
        try:
            profiles = json.loads(profile.read_text())['builds']
        except (ValueError,KeyError,TypeError):
            pass
    # A profile can update expected checksums, never file paths or patch instructions.
    candidates = [(GAME_VERSION,manifest,None)]
    for item in profiles if isinstance(profiles,list) else []:
        if not isinstance(item,dict) or item.get('version')!=version: continue
        hashes = item.get('hashes')
        mods = item.get('mods')
        if isinstance(hashes,dict) and hashes.keys()<=manifest.keys() and isinstance(mods,dict):
            candidates.append((version,{**manifest,**hashes},mods))
    best = None
    for label,expected,mods in candidates:
        changed = [key for key in actual if expected[key]!=actual[key]]
        if label!=version or changed:
            if best is None or len(changed)<len(best): best=changed
            continue
        if files.get('electron/out/main.js',b'').count(b'<script src="./js/dependencies.js">')!=1 or not files.get('electron/out/preload.js'):
            raise ValueError('The game loading interface has changed.')
        return dict(version=version,patched=patched,sources=sources,hashes=actual,mods=mods)
    raise ValueError(f'Happy Wheels {version} needs a verified compatibility profile. '
                     f'{len(best)} files changed: '+', '.join(best[:3])+'. No files were replaced.')


def recovery_dir(game):
    return game/'.jhwml-recovery'


def recover(game):
    backup = recovery_dir(game)
    journal = backup/'pending.json'
    if not journal.is_file(): return
    if not (backup/'owned').is_file(): raise ValueError('Unrecognized recovery folder')
    entries = json.loads(journal.read_text())
    for name,existed in reversed(entries):
        if name not in OUTPUTS: raise ValueError('Invalid recovery entry')
        old,live=backup/name,game/name
        if old.exists() or not existed:
            if live.exists():
                if live.is_dir(): shutil.rmtree(live)
                else: live.unlink()
            if old.exists(): old.replace(live)
    journal.unlink()


def commit(game,stage):
    backup=recovery_dir(game)
    if backup.exists():
        if not (backup/'owned').is_file() or (backup/'pending.json').exists():
            raise ValueError('Preserving existing recovery folder. Check its contents first.')
        shutil.rmtree(backup)
    backup.mkdir()
    (backup/'owned').touch()
    entries=[]
    journal=backup/'pending.json'
    try:
        for name in OUTPUTS:
            live,old=game/name,backup/name
            old.parent.mkdir(parents=True,exist_ok=True)
            live.parent.mkdir(parents=True,exist_ok=True)
            entries.append((name,live.exists()))
            temp=backup/'journal.tmp'
            temp.write_text(json.dumps(entries))
            temp.replace(journal)
            if live.exists(): live.replace(old)
            (stage/name).replace(live)
        journal.unlink()
    except Exception:
        recover(game)
        raise


@contextmanager
def staged(game,build):
    with tempfile.TemporaryDirectory(prefix='.jhwml-stage-',dir=game) as folder:
        stage=pathlib.Path(folder)
        (stage/'resources/webroot/js').mkdir(parents=True)
        for name in ORIGINALS:
            shutil.copy2(build['sources'][name],stage/name)
            if digest(stage/name)!=build['hashes'][name]: raise ValueError('Game changed during installation')
        for name in ('mods','resources/app.asar.unpacked'):
            if (game/name).is_dir():
                for path in [game/name,*(game/name).rglob('*')]:
                    if path.is_symlink() or getattr(path,'is_junction',lambda:False)():
                        raise ValueError('Cannot stage a linked directory: '+path.name)
                shutil.copytree(game/name,stage/name)
        yield stage



@contextmanager
def install_lock(game):
    # The OS releases the lock automatically if the launcher is interrupted.
    import os
    with (game/'.jhwml-install.lock').open('a+b') as lock:
        lock.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError('Another launcher is installing mods.') from error
        yield
