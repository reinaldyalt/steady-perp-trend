import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))
import bind
import main as bot


def test_nonce_shape():
    nonce = bind.nonce_for("predicted-perps-week-01", "acct", "agt_x")
    assert nonce.startswith("mf1:") and len(nonce) == 44


def test_trend_needs_agreement():
    rising = [100.0 + i for i in range(60)]
    falling = [200.0 - i for i in range(60)]
    assert bot.trend_up(rising)
    assert not bot.trend_up(falling)
    assert not bot.trend_up([100.0] * 10)


def test_vol_scale_never_levers_up():
    calm = [100.0] * 30
    wild = [100.0, 110.0] * 15
    assert bot.vol_scale(calm) == 1.0
    assert bot.vol_scale(wild) < 1.0


def test_gross_cap():
    assert sum(bot.WEIGHTS.values()) <= 0.27
