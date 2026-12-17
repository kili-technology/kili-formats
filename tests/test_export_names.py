import os
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from itertools import permutations
from pathlib import Path

import pytest
from PIL import Image

from kili_formats import (
    convert_from_kili_to_coco_format,
    convert_from_kili_to_voc_format,
)
from kili_formats.layout import (
    NAMED_APART,
    ExportNames,
    asset_label_files,
    image_filename,
    yolo_label_filename,
)
from kili_formats.tool.naming import safe_path

BOX_JOB = {
    "mlTask": "OBJECT_DETECTION",
    "tools": ["rectangle"],
    "content": {"categories": {"A": {"name": "A"}}},
    "instruction": "",
    "isChild": False,
    "required": True,
}
JOBS = {"BOX_JOB": BOX_JOB}
BOX = {
    "type": "rectangle",
    "categories": [{"name": "A"}],
    "boundingPoly": [
        {
            "normalizedVertices": [
                {"x": 0.1, "y": 0.3},
                {"x": 0.1, "y": 0.1},
                {"x": 0.3, "y": 0.1},
                {"x": 0.3, "y": 0.3},
            ]
        }
    ],
}
LABEL = {"jsonResponse": {"BOX_JOB": {"annotations": [BOX]}}}

# Image assets whose names differ by an extension or by case, in the order an export reads them,
# with the content type their media is served with
ASSETS = [
    ("photo", "image/jpeg"),
    ("photo.jpg", "image/jpeg"),
    ("photo.png", "image/png"),
    ("case.jpg", "image/jpeg"),
    ("case.JPG", "image/jpeg"),
]


def _save_image(path: str, width: int) -> None:
    """An image `width` pixels wide: its width tells which asset's it is."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (width, 4)).save(path, format="PNG" if path.endswith(".png") else "JPEG")


def _width(path: Path) -> int:
    with Image.open(path) as image:
        return image.width


def _distinct_case_aside(names):
    return len({name.casefold() for name in names}) == len(names)


def _readme_lines(names: ExportNames, left_out=()):
    """The lines of the README's note on the names two assets met, its first sentences aside."""
    (note,) = names.readme_notes(left_out)
    assert note.startswith(f"{NAMED_APART}\n")
    return note.splitlines()[1:]


def test_the_first_to_take_a_name_keeps_it_the_next_ones_are_numbered():
    names = ExportNames()

    assert [names.take("data/photo.jpg", asset) for asset in ("a", "b", "c")] == [
        "data/photo.jpg",
        "data/photo_2.jpg",
        "data/photo_3.jpg",
    ]


def test_names_differing_by_case_alone_are_one_name():
    names = ExportNames()

    assert names.take("case.jpg", "case.jpg") == "case.jpg"
    assert names.take("case.JPG", "case.JPG") == "case_2.JPG"
    assert names.take("Photos/photo.jpg", "Photos/photo.jpg") == "Photos/photo.jpg"
    assert names.take("photos/photo.jpg", "photos/photo.jpg") == "photos/photo_2.jpg"


def test_names_in_two_unicode_forms_are_one_name():
    names = ExportNames()
    composed, decomposed = "café.jpg", "café.jpg"

    assert names.take(composed, composed) == composed
    assert names.take(decomposed, decomposed) == "café_2.jpg"


def test_one_path_spelled_two_ways_is_one_name():
    names = ExportNames()

    assert names.take(os.path.join("data", "photo.jpg"), "a") == os.path.join("data", "photo.jpg")
    assert names.take("data/./photo.jpg", "b") == "data/./photo_2.jpg"


def test_a_number_may_be_another_asset_s_name_which_is_then_numbered_in_turn():
    names = ExportNames()

    assert [names.take(name, name) for name in ("photo.jpg", "photo.jpg", "photo_2.jpg")] == [
        "photo.jpg",
        "photo_2.jpg",
        "photo_2_2.jpg",
    ]


def test_a_name_a_file_already_has_is_numbered(tmp_path):
    (tmp_path / "photo_1.jpg").write_bytes(b"a frame the export wrote without a name")
    names = ExportNames()

    assert names.take(str(tmp_path / "photo_1.jpg"), "photo_1.jpg", os.path.exists) == str(
        tmp_path / "photo_1_2.jpg"
    )
    assert names.take(str(tmp_path / "other.jpg"), "other.jpg", os.path.exists) == str(
        tmp_path / "other.jpg"
    )


def test_a_name_given_back_is_free_again():
    names = ExportNames()
    names.take("photo.jpg", "a")

    names.give_back("PHOTO.JPG")

    assert names.take("photo.jpg", "b") == "photo.jpg"


def test_two_threads_never_get_one_name():
    names = ExportNames()

    def slow_take(_):
        # A check that waits between seeing a name free and taking it
        return names.take("photo.jpg", "photo.jpg", lambda _: time.sleep(0.001) or False)

    with ThreadPoolExecutor(8) as pool:
        taken = list(pool.map(slow_take, range(40)))

    assert _distinct_case_aside(taken)


def test_the_readme_gives_each_file_of_a_name_two_assets_met_with_its_asset():
    names = ExportNames()
    for path, external_id in [
        # A JPEG with no extension, saved as photo.jpg
        ("data/photo.jpg", "photo"),
        ("data/photo.jpg", "photo.jpg"),
        ("data/photo.png", "photo.png"),
        ("data/photo_2.jpg", "photo_2.jpg"),
        ("data/case.jpg", "case.jpg"),
        ("data/case.JPG", "case.JPG"),
    ]:
        names.take(path, external_id)

    assert _readme_lines(names) == [
        "- case.jpg: case.jpg",
        "- case_2.JPG: case.JPG",
        "- photo.jpg: photo",
        "- photo_2.jpg: photo.jpg",
        "- photo_2_2.jpg: photo_2.jpg",
    ]


# Assets two by two alike in each of two folders, the second folder's name differing by case alone
IN_FOLDERS = ["photo.jpg", "photo.JPG", "folder/photo.jpg", "Folder/photo.jpg"]
IN_FOLDERS_LINES = [
    "- folder/photo.jpg: folder/photo.jpg",
    "- Folder/photo_2.jpg: Folder/photo.jpg",
    "- photo.jpg: photo.jpg",
    "- photo_2.JPG: photo.JPG",
]


def test_the_readme_gives_a_file_with_its_folder():
    names = ExportNames()
    root = os.path.join("tmp", "images")

    taken = [names.take(os.path.join(root, *name.split("/")), name) for name in IN_FOLDERS]

    assert _readme_lines(names) == IN_FOLDERS_LINES
    written = {Path(os.path.relpath(path, root)).as_posix() for path in taken}
    assert {line[2:].split(": ")[0] for line in _readme_lines(names)} == written


def test_the_readme_gives_a_file_in_the_folder_it_is_written_to_whatever_its_external_id():
    names = ExportNames()
    for external_id in ("../photo.jpg", "/photo.jpg", "a\\photo.jpg", "a/photo.jpg"):
        names.take(f"data/{safe_path(external_id)}", external_id)

    assert _readme_lines(names) == [
        "- a/photo.jpg: a\\photo.jpg",
        "- a/photo_2.jpg: a/photo.jpg",
        "- photo.jpg: ../photo.jpg",
        "- photo_2.jpg: /photo.jpg",
    ]


def test_the_readme_gives_a_yolo_name_with_its_folder():
    names = ExportNames()

    for external_id in IN_FOLDERS:
        names.take_yolo_name(external_id)

    assert _readme_lines(names) == IN_FOLDERS_LINES


def test_the_readme_says_nothing_when_no_two_assets_met():
    names = ExportNames()
    names.take("data/photo.jpg", "photo.jpg")
    names.take("data/photo.png", "photo.png")

    assert names.readme_notes() == []


def test_the_readme_gives_a_file_numbered_for_a_file_already_there(tmp_path):
    (tmp_path / "photo_1.jpg").write_bytes(b"a frame the export wrote without a name")
    names = ExportNames()

    names.take(str(tmp_path / "photo_1.jpg"), "photo_1.jpg", os.path.exists)

    assert _readme_lines(names) == ["- photo_1_2.jpg: photo_1.jpg"]


def test_the_readme_leaves_out_the_assets_the_export_left_out():
    names = ExportNames()
    names.take("data/photo.jpg", "photo")
    names.take("data/photo.jpg", "photo.jpg")

    assert _readme_lines(names, left_out={"photo"}) == ["- photo_2.jpg: photo.jpg"]
    assert names.readme_notes(left_out={"photo", "photo.jpg"}) == []


def test_the_readme_leaves_out_a_name_given_back():
    names = ExportNames()
    names.take("data/photo.jpg", "photo")
    numbered = names.take("data/photo.jpg", "photo.jpg")

    names.give_back(numbered)

    # The first keeps its line: its file is written
    assert _readme_lines(names) == ["- photo.jpg: photo"]


@pytest.mark.parametrize(
    ("external_ids", "yolo_names"),
    [
        (
            ["photo", "photo.jpg", "photo.png", "PHOTO.JPEG"],
            ["photo", "photo_2.jpg", "photo_3.png", "PHOTO_4.JPEG"],
        ),
        (["case.jpg", "case.JPG"], ["case.jpg", "case_2.JPG"]),
        # A name that is not an image's is kept whole, as YOLO's label file keeps it
        (["archive.tar.gz", "archive.tar.gz"], ["archive.tar.gz", "archive.tar.gz_2"]),
        (["folder/photo.jpg", "folder/photo.png"], ["folder/photo.jpg", "folder/photo_2.png"]),
        # Free, the external id is given back as it is; numbered, its name inside the export
        (["../photo.jpg", "photo.png"], ["../photo.jpg", "photo_2.png"]),
        (["photo.jpg", "../photo.png"], ["photo.jpg", "photo_2.png"]),
    ],
)
def test_a_yolo_name_is_numbered_when_taken_image_extension_aside(external_ids, yolo_names):
    names = ExportNames()

    assert [names.take_yolo_name(external_id) for external_id in external_ids] == yolo_names


@pytest.mark.parametrize(
    ("assets", "yolo_names"),
    [
        # An asset with several labels writes <name>_label<n>.txt: a later asset named like one
        # of those is numbered, as is a numbered name meeting one
        (
            [("dup.jpg", 1), ("dup", 2), ("dup_2_label1.png", 1)],
            ["dup.jpg", "dup_2", "dup_2_label1_2.png"],
        ),
        ([("x.jpg", 2), ("x_label1.jpg", 1)], ["x.jpg", "x_label1_2.jpg"]),
        ([("x_label1.jpg", 1), ("x.jpg", 2)], ["x_label1.jpg", "x_2.jpg"]),
        ([("x.jpg", 2), ("x.png", 3)], ["x.jpg", "x_2.png"]),
        # An asset with no label writes nothing and takes no name
        ([("photo.jpg", 0), ("photo.png", 1)], ["photo.jpg", "photo.png"]),
    ],
)
def test_a_yolo_name_is_numbered_until_none_of_its_label_files_is_taken(assets, yolo_names):
    names = ExportNames()

    assert [names.take_yolo_name(external_id, count) for external_id, count in assets] == yolo_names


def test_the_readme_gives_each_yolo_name_two_assets_met_with_its_asset():
    names = ExportNames()
    for external_id, label_count in [
        ("photo.jpg", 1),
        ("photo.png", 1),
        ("x", 2),
        ("x_label1.jpg", 1),
        ("solo.jpg", 1),
    ]:
        names.take_yolo_name(external_id, label_count)

    assert _readme_lines(names) == [
        "- photo.jpg: photo.jpg",
        "- photo_2.png: photo.png",
        "- x: x",
        "- x_label1_2.jpg: x_label1.jpg",
    ]


def test_the_readme_names_a_yolo_asset_s_files_as_they_are_written():
    names = ExportNames()
    # The first of each pair keeps its external id, which names no file as it is
    for external_id in ("x.jpg/", "x.jpg", "a\\photo.jpg", "a/photo.jpg"):
        names.take_yolo_name(external_id)

    assert _readme_lines(names) == [
        "- a/photo.jpg: a\\photo.jpg",
        "- a/photo_2.jpg: a/photo.jpg",
        "- x.jpg: x.jpg/",
        "- x_2.jpg: x.jpg",
    ]


def test_coco_gives_each_image_its_own_file(tmp_path):
    """Laid out as an export lays COCO out: each image saved under a name of its own, which
    labels.json names."""
    names = ExportNames()
    data = tmp_path / "data"
    assets = []
    for width, (external_id, content_type) in enumerate(ASSETS, start=10):
        path = names.take(
            str(data / image_filename(external_id, content_type)), external_id, os.path.exists
        )
        _save_image(path, width)
        assets.append(
            {"externalId": external_id, "content": path, "jsonContent": "", "latestLabel": LABEL}
        )

    labels = convert_from_kili_to_coco_format(JOBS, assets, "project", "IMAGE", None, merged=True)

    file_names = [image["file_name"] for image in labels["images"]]
    assert file_names == [
        "data/photo.jpg",
        "data/photo_2.jpg",
        "data/photo.png",
        "data/case.jpg",
        "data/case_2.JPG",
    ]
    assert _distinct_case_aside(file_names)
    assert [_width(tmp_path / file_name) for file_name in file_names] == [10, 11, 12, 13, 14]
    assert _readme_lines(names) == [
        "- case.jpg: case.jpg",
        "- case_2.JPG: case.JPG",
        "- photo.jpg: photo",
        "- photo_2.jpg: photo.jpg",
    ]


def test_coco_names_an_image_left_at_its_url_apart_from_the_saved_ones(tmp_path):
    names = ExportNames()
    data = tmp_path / "data"
    saved = names.take(str(data / image_filename("photo", "image/jpeg")), "photo", os.path.exists)
    _save_image(saved, 10)
    # Not downloaded: labels.json names it after its external id, which the export numbers
    remote = names.take(str(data / safe_path("photo.jpg")), "photo.jpg", os.path.exists)
    assets = [
        {"externalId": "photo", "content": saved, "jsonContent": "", "latestLabel": LABEL},
        {
            "externalId": os.path.relpath(remote, data),
            "content": "https://example.com/photo.jpg",
            "jsonContent": "",
            "resolution": {"width": 11, "height": 4},
            "latestLabel": LABEL,
        },
    ]

    labels = convert_from_kili_to_coco_format(JOBS, assets, "project", "IMAGE", None, merged=True)

    assert [image["file_name"] for image in labels["images"]] == [
        "data/photo.jpg",
        "data/photo_2.jpg",
    ]
    assert _readme_lines(names) == ["- photo.jpg: photo", "- photo_2.jpg: photo.jpg"]


def _take_voc_names(names: ExportNames, asset, content_type: str, folder: Path):
    """The paths of an asset's image and of its XMLs, with their label files, as the class
    docstring has an export take them."""
    external_id = asset["externalId"]
    plain = str(folder / "images" / image_filename(external_id, content_type))
    image = names.take(plain, external_id, os.path.exists)
    if image != plain:
        asset = {**asset, "externalId": os.path.relpath(image, folder / "images")}
    files = asset_label_files(asset, "IMAGE", ["BOX_JOB"], json_interface={"jobs": JOBS})
    return image, [
        (names.take(str(folder / "labels" / f"{file.stem}.xml"), external_id, os.path.exists), file)
        for file in files
    ]


def test_pascal_voc_gives_each_image_its_own_file_and_xml(tmp_path):
    """Laid out as an export lays Pascal VOC out: each image and each XML under a name of its own,
    each XML naming its image."""
    names = ExportNames()
    images, xmls = tmp_path / "images", []
    for width, (external_id, content_type) in enumerate(ASSETS, start=10):
        asset = {"externalId": external_id, "latestLabel": LABEL}
        image, label_files = _take_voc_names(names, asset, content_type, tmp_path)
        _save_image(image, width)
        for xml, file in label_files:
            Path(xml).parent.mkdir(parents=True, exist_ok=True)
            Path(xml).write_text(
                convert_from_kili_to_voc_format(
                    file.json_response,
                    width,
                    4,
                    {"filename": os.path.relpath(image, images)},
                    ["BOX_JOB"],
                ),
                encoding="utf8",
            )
            xmls.append(Path(xml))

    assert [xml.relative_to(tmp_path).as_posix() for xml in xmls] == [
        "labels/photo.xml",
        "labels/photo_2.jpg.xml",
        "labels/photo.png.xml",
        "labels/case.jpg.xml",
        "labels/case_2.JPG.xml",
    ]
    filenames = [ET.parse(xml).getroot().findtext("filename") or "" for xml in xmls]
    assert filenames == ["photo.jpg", "photo_2.jpg", "photo.png", "case.jpg", "case_2.JPG"]
    assert _distinct_case_aside([xml.name for xml in xmls]) and _distinct_case_aside(filenames)
    assert [_width(images / filename) for filename in filenames] == [10, 11, 12, 13, 14]
    assert _readme_lines(names) == [
        "- case.jpg: case.jpg",
        "- case_2.JPG: case.JPG",
        "- photo.jpg: photo",
        "- photo_2.jpg: photo.jpg",
    ]


def test_no_pascal_voc_xml_has_the_name_of_another_asset_s_image(tmp_path):
    """Whoever pairs the files by name gets an image's own boxes, in whatever order the assets
    come."""
    external_ids = ["photo", "photo.jpg", "photo_2", "photo_2.jpg", "case.jpg", "case.JPG"]
    for order in permutations(external_ids, 4):
        names = ExportNames()
        image_assets, xmls = {}, []
        for external_id in order:
            asset = {"externalId": external_id, "latestLabel": LABEL}
            image, files = _take_voc_names(names, asset, "image/jpeg", tmp_path)
            image_assets[Path(image).name.casefold()] = external_id
            xmls += [(Path(xml).name.casefold(), external_id) for xml, _ in files]

        assert len(dict(xmls)) == len(order)
        for xml, external_id in xmls:
            name = xml.removesuffix(".xml")
            for image in (name, f"{name}.jpg"):
                assert image_assets.get(image, external_id) == external_id, order


def test_yolo_gives_each_image_its_own_label_file(tmp_path):
    """Laid out as an export lays YOLO out: each image asset under a name of its own, image
    extension aside, its image saved under its label file's name."""
    names = ExportNames()
    assets = [
        *[(external_id, content_type, [LABEL]) for external_id, content_type in ASSETS],
        ("dup.jpg", "image/jpeg", [LABEL]),
        ("dup", "image/jpeg", [LABEL, LABEL]),
        # Named like one of dup's label files once numbered
        ("dup_2_label1.png", "image/png", [LABEL]),
    ]
    pairs = []
    for width, (external_id, content_type, labels) in enumerate(assets, start=10):
        name = names.take_yolo_name(external_id, len(labels))
        asset = {"externalId": name, "latestLabels": labels}
        for file in asset_label_files(asset, "IMAGE", ["BOX_JOB"]):
            label_file = yolo_label_filename(file.stem)
            image = image_filename(file.stem, content_type)
            _save_image(str(tmp_path / "images" / image), width)
            pairs.append((label_file, image))

    assert pairs == [
        ("photo.txt", "photo.jpg"),
        ("photo_2.txt", "photo_2.jpg"),
        ("photo_3.txt", "photo_3.png"),
        ("case.txt", "case.jpg"),
        ("case_2.txt", "case_2.JPG"),
        ("dup.txt", "dup.jpg"),
        ("dup_2_label1.txt", "dup_2_label1.jpg"),
        ("dup_2_label2.txt", "dup_2_label2.jpg"),
        ("dup_2_label1_2.txt", "dup_2_label1_2.png"),
    ]
    label_files = [label_file for label_file, _ in pairs]
    assert _distinct_case_aside(label_files)
    # YOLO reads an image's labels in the label file of its name, image extension aside
    assert [yolo_label_filename(image) for _, image in pairs] == label_files
    assert [_width(tmp_path / "images" / image) for _, image in pairs] == [
        10,
        11,
        12,
        13,
        14,
        15,
        16,
        16,
        17,
    ]
    assert _readme_lines(names) == [
        "- case.jpg: case.jpg",
        "- case_2.JPG: case.JPG",
        "- dup.jpg: dup.jpg",
        "- dup_2: dup",
        "- dup_2_label1_2.png: dup_2_label1.png",
        "- photo: photo",
        "- photo_2.jpg: photo.jpg",
        "- photo_3.png: photo.png",
    ]
