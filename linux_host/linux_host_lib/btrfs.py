import shutil
import subprocess
import time
from datetime import UTC, datetime

import requests

from linux_host.linux_host_lib.linux_host_config import get_linux_host_config
from linux_host.linux_host_lib.telegram_alerts import send_telegram
from linux_host.linux_host_lib.utils import download_file_aria2, get_remote_file_size
from shared_lib.utils.cloudflare import CloudflareError


def prepare_version(area: str, version: str) -> None:
    """Download, verify, and atomically publish one version.

    The partial file stays in tmp/ after a network failure, so the next call
    resumes it. Only a size or SHA-256 failure discards it.
    """
    version_dir = get_linux_host_config().versions_dir / area / version
    if (version_dir / 'tiles.btrfs').is_file():
        return

    shutil.rmtree(version_dir, ignore_errors=True)
    tmp_dir = get_linux_host_config().tmp_dir / area / version

    base_url = f'https://btrfs.openfreemap.com/areas/{area}/{version}'
    url = f'{base_url}/tiles.btrfs'
    tmp_file = tmp_dir / 'tiles.btrfs'

    response = requests.get(f'{base_url}/SHA256SUMS', timeout=30)
    response.raise_for_status()
    expected_hash = next(
        (
            parts[0]
            for line in response.text.splitlines()
            if len(parts := line.split()) >= 2 and parts[1] == 'tiles.btrfs'
        ),
        None,
    )
    if not expected_hash:
        raise CloudflareError('tiles.btrfs is missing from SHA256SUMS')

    remote_size = get_remote_file_size(url)

    tmp_dir.mkdir(parents=True, exist_ok=True)
    partial_size = tmp_file.stat().st_size if tmp_file.is_file() else 0
    if partial_size > remote_size:
        # Cannot be a prefix of the remote file: start over.
        shutil.rmtree(tmp_dir)
        tmp_dir.mkdir(parents=True)
        partial_size = 0

    needed_space = (remote_size - partial_size) + 1024**3
    free_space = shutil.disk_usage(tmp_dir).free
    if free_space < needed_space:
        raise RuntimeError(
            f'not enough disk space. Needed: {needed_space}, free space: {free_space}'
        )

    start = time.monotonic()
    if partial_size != remote_size:
        # A failure here keeps the partial file for the next attempt.
        download_file_aria2(url, tmp_file, resume=True)

    if tmp_file.stat().st_size != remote_size:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise CloudflareError(
            f'incorrect file size: expected {remote_size}, got {tmp_file.stat().st_size}'
        )
    # aria2 control file, left only if an earlier attempt was killed mid-download.
    (tmp_dir / 'tiles.btrfs.aria2').unlink(missing_ok=True)

    digest = subprocess.run(
        ['sha256sum', str(tmp_file)], capture_output=True, text=True, check=True
    ).stdout.split()[0]
    if digest.lower() != expected_hash.lower():
        # A complete file with the wrong hash is not worth resuming.
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise RuntimeError(f'SHA-256 mismatch for {url}')

    version_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir.rename(version_dir)

    ledger = get_linux_host_config().download_ledger
    lines = ledger.read_text().splitlines() if ledger.is_file() else []
    count = sum(1 for line in lines if line.split()[1:3] == [area, version])
    with ledger.open('a') as f:
        f.write(
            f'{datetime.now(UTC).isoformat(timespec="seconds")} {area} {version} {remote_size}\n'
        )
    gb = remote_size / 1e9
    minutes = (time.monotonic() - start) / 60
    message = f'downloaded {area} {version} ({gb:.1f} GB, {minutes:.0f} min, download #{count + 1})'
    print(message)
    # A repeated download means a local image was lost, so only that alerts.
    if count > 0:
        send_telegram(message)
