import joblib
import numpy as np

from faultline import data
from faultline.train import TrainParams, save_local, train


def test_model_beats_mean_baseline():
    splits = data.time_split(data.make_synthetic(1500))
    result = train(splits, TrainParams(max_iter=100))
    assert np.isfinite(result.metrics["valid_mae"])
    assert result.metrics["valid_mae"] < 0.5 * result.metrics["baseline_mae"]
    assert result.params["max_iter"] == 100


def test_training_is_reproducible():
    splits = data.time_split(data.make_synthetic(800))
    a = train(splits, TrainParams(max_iter=50, seed=7)).metrics["valid_mae"]
    b = train(splits, TrainParams(max_iter=50, seed=7)).metrics["valid_mae"]
    assert a == b


def test_saved_model_round_trips(tmp_path):
    splits = data.time_split(data.make_synthetic(800))
    result = train(splits, TrainParams(max_iter=30))
    path = save_local(result, tmp_path / "nested" / "model.joblib")
    loaded = joblib.load(path)
    x = splits.valid[data.FEATURES].head(10)
    np.testing.assert_allclose(loaded.predict(x), result.pipeline.predict(x))
