"""Inventory local project files before removing their database owners."""
import errno
import os
import stat
from contextlib import contextmanager
from pathlib import Path


class UnsafeFile(Exception):
    pass


def roots(cur, hls_root):
    cur.execute("""SELECT config_key,config_value #>> '{}' AS value FROM public._systeminfo
                   WHERE config_key IN ('root_path','trans_directory')""")
    config = {row['config_key']: row['value'] for row in cur}
    root = Path(config.get('root_path') or '')
    trans = Path(config.get('trans_directory') or '')
    if (not root.is_absolute() or trans.is_absolute() or not trans.parts
            or '..' in trans.parts or trans.parts[0] == 'hls'):
        raise UnsafeFile
    data = root.resolve(strict=True) / trans
    if data.resolve(strict=True) != data:
        raise UnsafeFile
    return {'data': data, 'hls': hls_root}, trans


@contextmanager
def directory(root, parts):
    # Keep the parent open through stat/unlink. Never follow a symlink in
    # a case, run, or upload directory, even if replaced during a retry.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    try:
        for part in parts:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def fingerprint(info):
    if not stat.S_ISREG(info.st_mode):
        raise UnsafeFile
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def shared_paths(cur, excluded_artifacts=(), excluded_assets=()):
    cur.execute("""SELECT relative_path,storage_key FROM storage.artifact
                     WHERE id <> ALL(%s::uuid[])
                   UNION ALL
                   SELECT metadata #>> '{frames,start,relative_path}',
                          metadata #>> '{frames,end,relative_path}' FROM core.video_intake
                     WHERE video_asset_id IS NULL OR video_asset_id <> ALL(%s::uuid[])""",
                (list(excluded_artifacts), list(excluded_assets)))
    paths = {os.path.normpath(path) for row in cur for path in row.values() if path}
    # Segments are implicit dependencies of a registered playlist.
    return paths, {os.path.dirname(path) for path in paths if path.endswith('.m3u8')}


def inventory(config, case, run_ids, uploads, artifacts, protected):
    locations, trans = config
    if not case or Path(case).is_absolute() or Path(case).parts != (case,) or case == '..':
        raise UnsafeFile
    uploads_root = trans / case / 'projects' / 'uploads'
    trees = [prefix / str(run) for run in run_ids for prefix in
             (trans / case / 'projects' / 'runs', Path('hls') / case)]
    exact = set(uploads)
    for item in artifacts:
        path = item['relative_path'] or item['storage_key']
        if (item['storage_backend'] != 'local' or not path or item['storage_key'] not in (None, path)
                or '..' in Path(path).parts):
            raise UnsafeFile
        if not any(parent in Path(path).parents for parent in trees):
            exact.add(path)
    paths, playlists = protected
    manifest = {'roots': {}, 'files': {}, 'dirs': [], 'uploads_root': str(uploads_root)}

    def visit(path, fd, name, tree):
        if str(path) in paths or str(path) in playlists:
            return
        try:
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return
        if tree and stat.S_ISDIR(info.st_mode):
            child = os.open(name, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY, dir_fd=fd)
            try:
                for entry in os.listdir(child):
                    visit(path / entry, child, entry, True)
            finally:
                os.close(child)
            manifest['dirs'].append(str(path))
        else:
            manifest['files'][str(path)] = [fingerprint(info), info.st_size if info.st_nlink == 1 else 0]

    for path in [*trees, *map(Path, sorted(exact))]:
        tree = path in trees
        if '..' in path.parts or (not tree and uploads_root not in path.parents):
            raise UnsafeFile
        key = 'hls' if path.parts[0] == 'hls' else 'data'
        root = locations[key]
        info = root.stat()
        manifest['roots'][key] = [str(root), info.st_dev, info.st_ino]
        prefix = Path('hls') if key == 'hls' else trans
        if prefix not in path.parents:
            raise UnsafeFile
        parts = path.relative_to(prefix).parts
        try:
            with directory(root, parts[:-1]) as parent:
                visit(path, parent, parts[-1], tree)
        except FileNotFoundError:
            continue
        if not tree and path.parent != uploads_root:
            manifest['dirs'].append(str(path.parent))
    return manifest


def remove_files(config, manifest, protected):
    locations, trans = config
    paths, playlists = protected
    # Keep confirmed unlinks across partial retries. A missing path after
    # a crash is not proof that this attempt removed it or released space.
    stats = manifest.setdefault('cleanup', {
        'removed_files': 0, 'removed_bytes': 0, 'protected_files': 0, 'missing_files': 0,
    })
    for key, expected in manifest['roots'].items():
        root = locations[key]
        info = root.stat()
        if [str(root), info.st_dev, info.st_ino] != expected:
            raise UnsafeFile

    def remove(name, is_dir):
        path = Path(name)
        key = 'hls' if path.parts[0] == 'hls' else 'data'
        if key not in manifest['roots'] or path.is_absolute() or '..' in path.parts:
            raise UnsafeFile
        parts = path.relative_to('hls' if key == 'hls' else trans).parts
        if name in paths or name in playlists or any(str(p) in playlists for p in path.parents):
            if not is_dir:
                stats['protected_files'] += 1
            return
        try:
            with directory(locations[key], parts[:-1]) as fd:
                if is_dir:
                    try:
                        os.rmdir(parts[-1], dir_fd=fd)
                    except OSError as exc:
                        # A shared child can keep an otherwise empty run tree
                        # alive. Unexpected new output needs investigation.
                        if exc.errno != errno.ENOTEMPTY:
                            raise
                        if (Path(manifest['uploads_root']) not in path.parents
                                and not any(p.startswith(name + '/') for p in paths)):
                            raise
                else:
                    info = os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)
                    if fingerprint(info) != manifest['files'][name][0]:
                        raise UnsafeFile
                    os.unlink(parts[-1], dir_fd=fd)
                    stats['removed_files'] += 1
                    if info.st_nlink == 1:
                        stats['removed_bytes'] += info.st_size
        except FileNotFoundError:
            if not is_dir:
                stats['missing_files'] += 1

    for name in list(manifest['files']):
        remove(name, False)
        del manifest['files'][name]
    for name in manifest['dirs']:
        remove(name, True)
    return stats
