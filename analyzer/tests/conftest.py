from datetime import datetime, timedelta

import pytest

from analyzer.strategy.models import Candle

BASE = datetime(2026, 1, 1)


def make_candle(o: float, h: float, l: float, c: float, i: int = 0) -> Candle:
    return Candle(time=BASE + timedelta(hours=i), open=o, high=h, low=l, close=c)


@pytest.fixture
def make_candles():
    def _make(rows):
        return [make_candle(*row, i=i) for i, row in enumerate(rows)]

    return _make
