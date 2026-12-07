"""Container start: validate the config and prepare the certificates, as the deploy does.

Prints three lines for entrypoint.sh: the configured areas, the cert types in use and
whether nginx answers any Host on port 80 (1) or only the configured domain (0).
"""

import shutil
import sys
from pathlib import Path

from linux_host.linux_host_lib.config_loader import resolve_upload_cert_paths
from linux_host.linux_host_lib.linux_host_config import get_linux_host_config


CONFIG_PATH = Path('/data/ofm/config/linux_host/config.jsonc')
CERTS_DIR = Path('/data/nginx/certs')


def main() -> None:
    config = get_linux_host_config()

    # Same as upload_jsonc_config_and_certs in the deploy: only the current certs stay.
    CERTS_DIR.mkdir(parents=True, exist_ok=True)
    for old in CERTS_DIR.glob('ofm-*'):
        old.unlink()

    cert_types = set()
    for domain in config.domains:
        cert = domain['cert']
        cert_types.add(cert['type'])
        if cert['type'] != 'upload':
            continue
        # Relative paths are relative to the config file, as in the deploy.
        cert_file, key_file = resolve_upload_cert_paths(CONFIG_PATH, cert['cert_path'])
        if not cert_file.is_file() or not key_file.is_file():
            sys.exit(
                f'Certificate or key for {domain["domain"]} not found: {cert_file} {key_file}\n'
                'Mount both files at that path, see docs/docker.md.'
            )
        shutil.copyfile(cert_file, CERTS_DIR / f'ofm-{domain["slug"]}.cert')
        key_copy = CERTS_DIR / f'ofm-{domain["slug"]}.key'
        shutil.copyfile(key_file, key_copy)
        key_copy.chmod(0o600)

    # One domain without TLS: nginx answers any Host on port 80, see entrypoint.sh.
    catch_all = len(config.domains) == 1 and cert_types == {'none'}

    print(' '.join(config.areas))
    print(' '.join(sorted(cert_types)))
    print('1' if catch_all else '0')


if __name__ == '__main__':
    main()
