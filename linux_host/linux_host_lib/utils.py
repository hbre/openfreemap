import os
import subprocess
import sys
from pathlib import Path

import requests

from shared_lib.utils.cloudflare import CloudflareError


def assert_sudo():
    if os.geteuid() != 0:
        sys.exit('  needs sudo')


def assert_linux():
    if not sys.platform.startswith('linux'):
        sys.exit('  needs to be run on Linux')


NGINX_PID_FILE = Path('/var/run/nginx.pid')  # as set in nginx.conf


def start_nginx() -> None:
    """Start nginx if it is not running. Uses systemd when the host has it."""
    if _has_systemd():
        subprocess.run(['systemctl', 'start', 'nginx'], check=True)
        return
    # Without systemd (e.g. in a container) nginx runs as its own daemon.
    if not _nginx_running():
        subprocess.run(['nginx'], check=True)


def reload_nginx() -> None:
    if _has_systemd():
        subprocess.run(['systemctl', 'reload', 'nginx'], check=True)
    else:
        subprocess.run(['nginx', '-s', 'reload'], check=True)


def _nginx_running() -> bool:
    # A stale PID file can name a process that is not nginx, so check its name too.
    try:
        pid = int(NGINX_PID_FILE.read_text().strip())
        return Path(f'/proc/{pid}/comm').read_text().strip() == 'nginx'
    except (OSError, ValueError):
        return False


def _has_systemd() -> bool:
    return Path('/run/systemd/system').is_dir()


def get_remote_file_size(url: str) -> int:
    r = requests.head(url, timeout=30)
    r.raise_for_status()
    size = r.headers.get('Content-Length')
    if not size:
        raise CloudflareError(f'missing Content-Length for {url}')
    return int(size)


def _env_value(*names: str) -> str | None:
    for name in names:
        if value := os.environ.get(name):
            return value
    return None


def download_file_aria2(url: str, local_file: Path, *, resume: bool = False) -> None:
    """Download url to local_file. With resume, an existing partial file is continued."""
    print(f'  downloading {url} into {local_file}')
    if not resume:
        local_file.unlink(missing_ok=True)

    # aria2c does not read the proxy variables from the environment, so pass them explicitly.
    proxy_args = []
    if proxy := _env_value('HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy'):
        proxy_args.append(f'--all-proxy={proxy}')
    if no_proxy := _env_value('NO_PROXY', 'no_proxy'):
        proxy_args.append(f'--no-proxy={no_proxy}')

    args = [
        'aria2c',
        *proxy_args,
        '--split=8',
        '--max-connection-per-server=8',
        *(['--continue=true'] if resume else []),
        '--file-allocation=none',
        '--min-split-size=1M',
        # Progress once a minute instead of every second, no result table, errors still shown.
        '--console-log-level=warn',
        '--summary-interval=60',
        '--show-console-readout=false',
        '--download-result=hide',
        '-d',
        local_file.parent,
        '-o',
        local_file.name,
        url,
    ]
    code = subprocess.run(args).returncode
    # Local, not Cloudflare: negative = killed by a signal (e.g. OOM); 9, 13-18: disk
    # full, file exists, rename, open/create/IO, mkdir; 28: bad option (code/aria2 version)
    if code < 0 or code in {9, 13, 14, 15, 16, 17, 18, 28}:
        raise RuntimeError(f'aria2c exit {code} for {url}')
    if code != 0:
        raise CloudflareError(f'aria2c exit {code} for {url}')
