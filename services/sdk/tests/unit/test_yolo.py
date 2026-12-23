"""The best box per target from one predict (services/vision/docs/vision.md#object-detection)."""

from __future__ import annotations

from types import SimpleNamespace

from services.sdk import yolo
from services.sdk.result import DetectResult

CENTRE, LEFT = [860.0, 400.0, 1060.0, 930.0], [0.0, 400.0, 100.0, 930.0]


class Box(list):
    def tolist(self) -> list:
        return list(self)


class FakeModel:
    def __init__(self, *found: tuple[int, float, list[float]]) -> None:
        self.found, self.predicts = found, []

    def predict(self, image: object, **kwargs: object) -> list:
        self.predicts.append(kwargs)
        boxes = [SimpleNamespace(cls=[c], conf=[conf], xyxy=[Box(xyxy)]) for c, conf, xyxy in self.found]
        return [SimpleNamespace(names={0: "person", 1: "chair"}, boxes=boxes)]


def test_one_predict_gives_each_target_its_most_confident_box() -> None:
    model = FakeModel((0, 0.5, LEFT), (0, 0.8, CENTRE), (1, 0.9, LEFT))
    results = yolo.detect(model, SimpleNamespace(shape=(1080, 1920, 3)), ["person", "bottle"])
    assert results == {"person": DetectResult(True, 0.0, 1.02, 0.8), "bottle": DetectResult(False)}
    assert model.predicts == [{"imgsz": yolo.IMGSZ, "conf": yolo.CONF, "verbose": False}]
