from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from linux_host.linux_host_lib import linux_host_config, sync, versions


@pytest.fixture
def config(tmp_path, monkeypatch):
    config = SimpleNamespace(
        areas=('planet', 'monaco'),
        local_areas=('monaco',),
        versions_dir=tmp_path / 'versions',
        mnt_dir=tmp_path / 'mnt',
        tmp_dir=tmp_path / 'tmp',
        deployed_versions_dir=tmp_path / 'deployed',
    )
    monkeypatch.setattr(versions, 'get_linux_host_config', lambda: config)
    monkeypatch.setattr(sync, 'get_linux_host_config', lambda: config)
    return config


def place_image(config, area, version):
    image = config.versions_dir / area / version / 'tiles.btrfs'
    image.parent.mkdir(parents=True)
    image.write_bytes(b'image')
    return image


def test_local_area_uses_newest_local_version_without_remote_lookup(config, monkeypatch):
    place_image(config, 'monaco', 'local_20260101')
    place_image(config, 'monaco', 'local_20260202')
    # Ignored: still being copied, and a name that does not belong in a URL.
    (config.versions_dir / 'monaco' / 'local_20260303').mkdir()
    place_image(config, 'monaco', 'local_2027 new')

    looked_up = []

    def fake_remote(area):
        looked_up.append(area)
        return f'remote-{area}'

    monkeypatch.setattr(versions, 'get_deployed_version', fake_remote)

    assert versions.get_remote_deployed_versions() == {
        'planet': 'remote-planet',
        'monaco': 'local_20260202',
    }
    assert looked_up == ['planet']


def test_missing_local_image_fails(config, monkeypatch):
    monkeypatch.setattr(versions, 'get_deployed_version', lambda area: 'remote')

    with pytest.raises(FileNotFoundError, match='local area monaco'):
        versions.get_remote_deployed_versions()


def test_mounts_newest_and_live_local_versions_only(config):
    for name in ('local_1', 'local_2', 'local_3'):
        place_image(config, 'monaco', name)
    config.deployed_versions_dir.mkdir()
    (config.deployed_versions_dir / 'monaco.txt').write_text('local_2')

    assert versions.get_local_versions_to_mount('monaco') == {'local_2', 'local_3'}


def test_garbage_collect_never_deletes_local_versions(config, monkeypatch):
    local_image = place_image(config, 'monaco', 'local_1')
    remote_image = place_image(config, 'monaco', '20260101_000000_pt')
    unmounted = []
    monkeypatch.setattr(sync, '_remove_mount', lambda mnt: unmounted.append(mnt.name) or True)

    sync.garbage_collect({})

    assert local_image.is_file()
    assert not remote_image.exists()
    assert 'monaco-local_1' in unmounted


def test_no_candidate_lookup_when_all_areas_are_local(config, monkeypatch):
    config.local_areas = config.areas
    monkeypatch.setattr(sync, 'get_versions_by_area', lambda areas: pytest.fail('network access'))

    assert sync.get_candidates() == {}


@pytest.mark.parametrize('download_assets', [True, False])
def test_download_assets_switch(config, monkeypatch, download_assets):
    config.download_assets = download_assets
    config.download_window = None
    config.auto_update = False
    for name in (
        'assert_linux',
        'assert_sudo',
        'start_nginx',
        'reconcile_mounts',
        'write_nginx_config_if_changed',
        'write_version_files',
        'garbage_collect',
        'prepare_version',
    ):
        monkeypatch.setattr(sync, name, lambda *args: None)
    monkeypatch.setattr(sync, 'host_lock', nullcontext)
    monkeypatch.setattr(
        sync, 'get_remote_deployed_versions', lambda: dict.fromkeys(config.areas, 'v')
    )
    calls = []
    monkeypatch.setattr(sync, 'download_assets', lambda: calls.append(True))

    sync.full_sync()

    assert calls == ([True] if download_assets else [])


def test_local_areas_must_be_in_areas(tmp_path, monkeypatch):
    jsonc_path = tmp_path / 'config' / 'linux_host' / 'config.jsonc'
    jsonc_path.parent.mkdir(parents=True)
    jsonc_path.touch()
    monkeypatch.setattr(
        linux_host_config,
        'read_linux_host_jsonc_config',
        lambda path: {'areas': ['monaco'], 'local_areas': ['planet']},
    )
    monkeypatch.setattr(linux_host_config.Path, 'exists', lambda path: False)
    monkeypatch.setattr(linux_host_config.Path, 'is_file', lambda path: True)

    with pytest.raises(ValueError, match='local_areas must be in areas'):
        linux_host_config.LinuxHostConfig()
