from datetime import UTC, datetime

import pytest

from linux_host.linux_host_lib.linux_host_config import (
    is_download_window_open,
    parse_download_window,
)


def test_missing_window_is_always_open():
    assert parse_download_window(None) is None
    assert is_download_window_open(None, datetime(2026, 1, 1, 3, 0, tzinfo=UTC))


@pytest.mark.parametrize(
    ('hour', 'expected'),
    [(0, False), (1, True), (6, True), (7, False), (23, False)],
)
def test_window_within_one_day(hour, expected):
    window = parse_download_window('01:00-07:00')
    assert is_download_window_open(window, datetime(2026, 1, 1, hour, 30, tzinfo=UTC)) is expected


@pytest.mark.parametrize(
    ('hour', 'expected'),
    [(21, False), (22, True), (23, True), (0, True), (5, True), (6, False)],
)
def test_window_crossing_midnight(hour, expected):
    window = parse_download_window('22:00-06:00')
    assert is_download_window_open(window, datetime(2026, 1, 1, hour, 0, tzinfo=UTC)) is expected


@pytest.mark.parametrize('value', ['0100-0700', '01:00', '25:00-07:00', '01:00-01:00', 'abc'])
def test_invalid_window_is_rejected(value):
    with pytest.raises(ValueError, match='download_window|start and end'):
        parse_download_window(value)
