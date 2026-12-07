import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from linux_host.linux_host_lib import nginx_config_gen, utils


TEMPLATES_DIR = Path(__file__).resolve().parents[1] / 'linux_host' / 'nginx_templates'


@pytest.fixture(autouse=True)
def fake_config(monkeypatch, tmp_path):
    config = SimpleNamespace(
        nginx_templates_dir=TEMPLATES_DIR,
        mnt_dir=tmp_path / 'mnt',
        versions_dir=tmp_path / 'versions',
        root_redirect_url=None,
        backup_mode=False,
    )
    monkeypatch.setattr(nginx_config_gen, 'get_linux_host_config', lambda: config)


def render(cert: dict) -> str:
    domain = {'domain': 'tiles.example.com', 'slug': 'tiles_example_com', 'cert': cert}
    return nginx_config_gen.create_nginx_conf(domain, {}, {})


def test_cert_none_serves_plain_http_only():
    conf = render({'type': 'none'})

    assert 'listen 80;' in conf
    assert '443' not in conf
    assert 'ssl_' not in conf
    assert ' ssl;' not in conf
    assert 'return 308' not in conf
    assert 'acme_' not in conf
    assert '__' not in conf.replace('__TILEJSON_DOMAIN__', '')


def test_cert_none_catch_all_answers_any_host(monkeypatch):
    monkeypatch.setenv('OFM_HTTP_CATCH_ALL', '1')
    conf = render({'type': 'none'})

    assert 'listen 80 default_server;' in conf
    assert 'listen [::]:80 default_server;' in conf
    assert 'server_name _;' in conf
    assert 'server_name tiles_example_com' not in conf
    # TileJSON still points at the configured domain
    assert "sub_filter '__TILEJSON_DOMAIN__' 'tiles.example.com';" in conf


def test_catch_all_does_not_apply_to_tls(monkeypatch):
    monkeypatch.setenv('OFM_HTTP_CATCH_ALL', '1')
    conf = render({'type': 'dummy'})

    assert 'server_name tiles_example_com tiles.example.com;' in conf
    assert 'default_server' not in conf


def test_tls_cert_keeps_https_server_and_redirect():
    conf = render({'type': 'letsencrypt', 'email': 'admin@example.com'})

    assert 'listen 443 ssl;' in conf
    assert 'http2 on;' in conf
    assert 'return 308 https://$host$request_uri;' in conf
    assert 'acme_certificate ofm_tiles_example_com' in conf


def test_nginx_uses_systemd_when_present(monkeypatch):
    calls = []
    monkeypatch.setattr(utils, '_has_systemd', lambda: True)
    monkeypatch.setattr(utils.subprocess, 'run', lambda args, **kw: calls.append(args))

    utils.start_nginx()
    utils.reload_nginx()

    assert calls == [['systemctl', 'start', 'nginx'], ['systemctl', 'reload', 'nginx']]


def test_nginx_without_systemd_uses_nginx_binary(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(utils, '_has_systemd', lambda: False)
    monkeypatch.setattr(utils, 'NGINX_PID_FILE', tmp_path / 'nginx.pid')
    monkeypatch.setattr(utils.subprocess, 'run', lambda args, **kw: calls.append(args))

    utils.start_nginx()
    utils.reload_nginx()

    assert calls == [['nginx'], ['nginx', '-s', 'reload']]


def test_stale_pid_file_of_another_process_starts_nginx(monkeypatch, tmp_path):
    calls = []
    pid_file = tmp_path / 'nginx.pid'
    pid_file.write_text(str(os.getpid()))
    monkeypatch.setattr(utils, '_has_systemd', lambda: False)
    monkeypatch.setattr(utils, 'NGINX_PID_FILE', pid_file)
    monkeypatch.setattr(utils.subprocess, 'run', lambda args, **kw: calls.append(args))

    utils.start_nginx()

    assert calls == [['nginx']]
