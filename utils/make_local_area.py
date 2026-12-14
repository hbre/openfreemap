#!/usr/bin/env -S uv run --with pmtiles==3.8.2 python -P
"""
Build a tiles.btrfs for local_areas from a PMTiles extract.

Runs as root inside a privileged tileserver container, see make_local_area.sh.
"""

import hashlib
import json
import pwd
import shutil
import sqlite3
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import click
from pmtiles.reader import MmapSource, Reader, all_tiles  # pyright: ignore[reportMissingImports]

from tilegen.tilegen_lib.btrfs import build_btrfs_image


DATA_DIR = Path('/data/ofm/linux_host')


def pmtiles_to_mbtiles(pmtiles_path: Path, mbtiles_path: Path) -> int:
    """Write the MBTiles schema of Planetiler's compact mode, which extract_mbtiles reads."""
    mbtiles_path.unlink(missing_ok=True)

    with pmtiles_path.open('rb') as fp, sqlite3.connect(mbtiles_path) as conn:
        source = MmapSource(fp)
        reader = Reader(source)
        header = reader.header()

        conn.executescript("""
            create table metadata (name text, value text);
            create table tiles_data (tile_data_id integer primary key, tile_data blob);
            create table tiles_shallow (
                zoom_level integer, tile_column integer, tile_row integer, tile_data_id integer
            );
        """)

        ids: dict[bytes, int] = {}
        count = 0
        for (z, x, y), data in all_tiles(source):
            digest = hashlib.sha256(data).digest()
            if digest not in ids:
                ids[digest] = len(ids) + 1
                conn.execute('insert into tiles_data values (?, ?)', (ids[digest], data))
            # MBTiles counts rows from the bottom (TMS).
            conn.execute(
                'insert into tiles_shallow values (?, ?, ?, ?)', (z, x, 2**z - 1 - y, ids[digest])
            )
            count += 1

        metadata = dict(reader.metadata())
        metadata.pop('tilestats', None)
        vector_layers = metadata.pop('vector_layers')

        west, south, east, north = (
            header[key] / 1e7 for key in ('min_lon_e7', 'min_lat_e7', 'max_lon_e7', 'max_lat_e7')
        )
        metadata |= {
            'json': json.dumps({'vector_layers': vector_layers}),
            'bounds': f'{west},{south},{east},{north}',
            'center': f'{(west + east) / 2},{(south + north) / 2},{header["min_zoom"]}',
            'minzoom': header['min_zoom'],
            'maxzoom': header['max_zoom'],
        }
        conn.executemany(
            'insert into metadata values (?, ?)',
            [(name, str(value)) for name, value in metadata.items()],
        )

    return count


def prepare_container() -> None:
    """What a tilegen server has and the tileserver image lacks."""
    if not shutil.which('sudo') or not shutil.which('rsync'):
        subprocess.run(['apt-get', 'update'], check=True)
        subprocess.run(
            ['apt-get', 'install', '-y', '--no-install-recommends', 'sudo', 'rsync'], check=True
        )

    try:
        pwd.getpwnam('ofm')
    except KeyError:
        subprocess.run(['useradd', '--system', '--user-group', 'ofm'], check=True)

    # Same as the tileserver entrypoint: every loop device the kernel hands out must exist.
    for i in range(256):
        if not Path(f'/dev/loop{i}').exists():
            subprocess.run(['mknod', '-m', '0660', f'/dev/loop{i}', 'b', '7', str(i)], check=True)


@click.command()
@click.argument('pmtiles_path', type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument('area', type=click.Choice(['planet', 'monaco']))
@click.argument('name')
def cli(pmtiles_path: Path, area: str, name: str):
    """
    Build versions/AREA/local_<date>_NAME/tiles.btrfs from PMTILES_PATH.
    """
    prepare_container()

    version = f'local_{datetime.now(UTC):%Y%m%d_%H%M%S}_{name}'
    # In the data volume, so the final rename is atomic. The sync does not look here.
    run_folder = DATA_DIR / 'local_build' / version
    run_folder.mkdir(parents=True)

    count = pmtiles_to_mbtiles(pmtiles_path, run_folder / 'tiles.mbtiles')
    print(f'{count} tiles converted, building tiles.btrfs')

    # 'monaco' picks the 1G work image instead of the planet-sized one.
    build_btrfs_image(run_folder, 'monaco')

    version_dir = DATA_DIR / 'versions' / area / version
    version_dir.mkdir(parents=True)
    (run_folder / 'tiles.btrfs').rename(version_dir / 'tiles.btrfs')
    shutil.rmtree(run_folder)
    print(f'DONE: {version_dir}/tiles.btrfs')


if __name__ == '__main__':
    cli()
