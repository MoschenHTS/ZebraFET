"""
test_photo_import_depth.py — Imported photos are stored as 8-bit RGB JPEGs.

Microscope cameras export 12- and 16-bit greyscale TIFFs. Pillow's
convert("RGB") clips those modes at 255 instead of scaling them, so they are
scaled from 0 to the image's maximum. 8-bit images keep the plain conversion.
"""
import os
import sqlite3
import uuid

import numpy as np
import pytest
from PIL import Image

from src.core.project_manager import ProjectManager, _photo_to_rgb

CONCENTRATIONS = [
    {"id": "ctrl", "type": "Control", "value": 0.0, "replicates": 1, "wells": 1, "per_plate": True},
]


@pytest.fixture
def project(tmp_path):
    m = ProjectManager.create_new(
        str(tmp_path / "Depth"), {"project_name": "Depth", "num_days": 1, "num_plates": 1}
    )
    m.set_concentrations(CONCENTRATIONS, required_embryos=1, required_plates=1)
    m.commit_plate_layout({"1": {"A1": "ctrl"}})
    yield m
    m.close()


def _gradient(maximum: int, dtype) -> np.ndarray:
    return np.linspace(0, maximum, 64 * 64).reshape(64, 64).astype(dtype)


def _grey(img: Image.Image) -> np.ndarray:
    rgb = np.asarray(img)
    assert (rgb[..., 0] == rgb[..., 1]).all() and (rgb[..., 1] == rgb[..., 2]).all()
    return rgb[..., 0].astype(int)


class TestScaling:
    def test_twelve_bit_data_spans_the_full_range(self):
        img = Image.fromarray(_gradient(4095, np.uint16))
        assert img.mode == "I;16"
        out = _grey(_photo_to_rgb(img))
        assert out.min() == 0 and out.max() == 255
        assert (np.diff(out.ravel()) >= 0).all()
        assert (out == 255).mean() < 0.01

    def test_scaling_is_linear(self):
        data = np.array([[0, 1000, 2000, 4000]], dtype=np.uint16)
        out = _grey(_photo_to_rgb(Image.fromarray(data)))
        assert out.tolist() == [[0, 63, 127, 255]]

    def test_negative_integers_clip_to_black(self):
        data = np.array([[-500, 0, 1000]], dtype=np.int32)
        out = _grey(_photo_to_rgb(Image.fromarray(data)))
        assert out.tolist() == [[0, 0, 255]]

    def test_float_images_are_not_truncated(self):
        data = np.array([[0.0, 0.25, 0.5]], dtype=np.float32)
        out = _grey(_photo_to_rgb(Image.fromarray(data)))
        assert out[0, 0] == 0 and out[0, 2] == 255
        assert 120 <= out[0, 1] <= 135

    def test_an_all_black_image_stays_black(self):
        img = Image.fromarray(np.zeros((8, 8), dtype=np.uint16))
        out = _photo_to_rgb(img)
        assert out.mode == "RGB" and out.size == (8, 8)
        assert _grey(out).max() == 0

    @pytest.mark.parametrize("mode", ["RGB", "L", "RGBA", "P"])
    def test_eight_bit_modes_keep_the_plain_conversion(self, mode):
        src = Image.fromarray(np.random.default_rng(1).integers(0, 256, (16, 16, 3), dtype=np.uint8))
        img = src.convert(mode)
        assert _photo_to_rgb(img).tobytes() == img.convert("RGB").tobytes()


class TestStoredPhoto:
    def test_a_sixteen_bit_tiff_is_not_stored_white(self, project, tmp_path):
        source = tmp_path / "axiocam.tif"
        Image.fromarray(_gradient(4095, np.uint16)).save(source)

        rel = project.add_photo_to_well(1, 1, "A1", str(source))
        assert rel is not None
        with Image.open(project.get_full_photo_path(rel)) as stored:
            grey = np.asarray(stored.convert("L")).astype(int)
        assert (grey >= 250).mean() < 0.05
        assert abs(grey.mean() - 127) < 10


class TestFailedInsert:
    def test_no_file_is_left_behind(self, project, tmp_path, monkeypatch):
        source = tmp_path / "shot.png"
        Image.new("RGB", (16, 16), (90, 90, 90)).save(source)

        fixed = uuid.UUID("0123456789abcdef0123456789abcdef")
        monkeypatch.setattr(uuid, "uuid4", lambda: fixed)
        clash = "photos/Day_1/A1_Plate1_01234567.jpg"
        conn = sqlite3.connect(project.db_path)
        conn.execute(
            "INSERT INTO well_photos (day, plate_index, well_id, relative_path, added_at) "
            "VALUES (1, 1, 'A1', ?, '')", (clash,),
        )
        conn.commit()
        conn.close()

        assert project.add_photo_to_well(1, 1, "A1", str(source)) is None
        day_dir = os.path.join(project.project_dir, "photos", "Day_1")
        assert os.listdir(day_dir) == []

    def test_an_existing_file_is_never_overwritten(self, project, tmp_path, monkeypatch):
        source = tmp_path / "shot.png"
        Image.new("RGB", (16, 16), (90, 90, 90)).save(source)
        names = iter([
            uuid.UUID("0123456789abcdef0123456789abcdef"),
            uuid.UUID("fedcba9876543210fedcba9876543210"),
        ])
        monkeypatch.setattr(uuid, "uuid4", lambda: next(names))
        day_dir = os.path.join(project.project_dir, "photos", "Day_1")
        os.makedirs(day_dir, exist_ok=True)
        taken = os.path.join(day_dir, "A1_Plate1_01234567.jpg")
        with open(taken, "wb") as fh:
            fh.write(b"existing")

        rel = project.add_photo_to_well(1, 1, "A1", str(source))
        assert rel == "photos/Day_1/A1_Plate1_fedcba98.jpg"
        with open(taken, "rb") as fh:
            assert fh.read() == b"existing"
