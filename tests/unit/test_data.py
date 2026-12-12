import pandas as pd
import pytest

from faultline import data


def test_synthetic_has_full_schema():
    df = data.make_synthetic(500)
    assert list(df.columns) == [data.TIMESTAMP, *data.FEATURES, data.TARGET]
    assert len(df) == 500
    assert (df[data.TARGET] >= 0).all()
    assert df["hr"].between(0, 23).all()


def test_synthetic_is_deterministic():
    pd.testing.assert_frame_equal(
        data.make_synthetic(100, seed=3), data.make_synthetic(100, seed=3)
    )


def test_time_split_is_ordered_and_disjoint():
    s = data.time_split(data.make_synthetic(1000))
    assert len(s.train) == 600 and len(s.valid) == 100 and len(s.live) == 300
    assert s.train[data.TIMESTAMP].max() < s.valid[data.TIMESTAMP].min()
    assert s.valid[data.TIMESTAMP].max() < s.live[data.TIMESTAMP].min()


@pytest.mark.parametrize("train_frac,valid_frac", [(0, 0.1), (0.6, 0.5), (1.2, 0.1)])
def test_time_split_rejects_bad_fractions(train_frac, valid_frac):
    with pytest.raises(ValueError):
        data.time_split(data.make_synthetic(100), train_frac, valid_frac)


def test_load_hourly_parses_uci_format(tmp_path):
    # Two rows in the exact column layout of UCI hour.csv, deliberately out of order.
    csv = tmp_path / "hour.csv"
    csv.write_text(
        "instant,dteday,season,yr,mnth,hr,holiday,weekday,workingday,weathersit,"
        "temp,atemp,hum,windspeed,casual,registered,cnt\n"
        "2,2011-01-01,1,0,1,1,0,6,0,1,0.22,0.2727,0.8,0,8,32,40\n"
        "1,2011-01-01,1,0,1,0,0,6,0,1,0.24,0.2879,0.81,0,3,13,16\n"
    )
    df = data.load_hourly(csv)
    assert list(df.columns) == [data.TIMESTAMP, *data.FEATURES, data.TARGET]
    assert df[data.TARGET].tolist() == [16, 40]
    assert df[data.TIMESTAMP].iloc[1] == pd.Timestamp("2011-01-01 01:00")


def test_load_hourly_reports_missing_columns(tmp_path):
    csv = tmp_path / "hour.csv"
    csv.write_text("dteday,hr,cnt\n2011-01-01,0,16\n")
    with pytest.raises(ValueError, match="missing columns"):
        data.load_hourly(csv)
