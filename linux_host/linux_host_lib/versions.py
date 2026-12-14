import re

from linux_host.linux_host_lib.linux_host_config import get_linux_host_config
from shared_lib.utils.get_version import get_deployed_version


# Hand-placed versions of local_areas. The sync never deletes these directories.
LOCAL_PREFIX = 'local_'


def get_newest_local_version(area: str) -> str | None:
    """The last versions/<area>/local_*/ by name that holds a tiles.btrfs."""
    images = (get_linux_host_config().versions_dir / area).glob(f'{LOCAL_PREFIX}*/tiles.btrfs')
    # The name ends up in URLs and in the nginx config.
    return max(
        (
            image.parent.name
            for image in images
            if re.fullmatch(rf'{LOCAL_PREFIX}[A-Za-z0-9_-]+', image.parent.name)
        ),
        default=None,
    )


def get_local_versions_to_mount(area: str) -> set[str]:
    """The newest local version, and the live one which nginx may still reference."""
    config = get_linux_host_config()
    wanted: set[str] = set()
    if area in config.local_areas and (newest := get_newest_local_version(area)):
        wanted.add(newest)
    version_file = config.deployed_versions_dir / f'{area}.txt'
    if version_file.is_file():
        wanted.add(version_file.read_text().strip())
    return wanted


def get_remote_deployed_versions() -> dict[str, str]:
    print('Fetching remote deployed version files')

    remote_versions: dict[str, str] = {}
    for area in get_linux_host_config().areas:
        if area in get_linux_host_config().local_areas:
            # Placed by hand, see local_areas in the schema.
            version = get_newest_local_version(area)
            if version is None:
                area_dir = get_linux_host_config().versions_dir / area
                raise FileNotFoundError(
                    f'local area {area}: missing {area_dir}/{LOCAL_PREFIX}<date>/tiles.btrfs'
                )
            remote_versions[area] = version
            print(f'  local area {area}: version {version}, nothing downloaded')
            continue
        remote_versions[area] = get_deployed_version(area)
        print(f'  remote deployed version {area}: {remote_versions[area]}')

    return remote_versions


def write_version_files(remote_versions: dict[str, str]) -> None:
    for area, deployed_version in remote_versions.items():
        local_version_file = get_linux_host_config().deployed_versions_dir / f'{area}.txt'
        try:
            local_version_old = local_version_file.read_text().strip()
        except OSError:
            local_version_old = None

        if deployed_version != local_version_old:
            get_linux_host_config().deployed_versions_dir.mkdir(exist_ok=True, parents=True)
            local_version_file.write_text(deployed_version)
            print(f'  switched {area} {local_version_old} → {deployed_version}')
