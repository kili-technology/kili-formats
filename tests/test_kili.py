import copy

import pytest

from kili_formats.exceptions import (
    MissingAssetSizeError,
    MissingPageSizesError,
    MissingResolutionError,
    NotCompatibleOptions,
)
from kili_formats.kili import convert_to_pixel_coords
from src.kili_formats.tool.annotations_to_json_response import (
    AnnotationsToJsonResponseConverter,
)

from .fakes.image import (
    image_asset,
    image_asset_rotated,
    image_project,
    image_project_asset_normalized,
    image_project_asset_unnormalized,
    image_rotated_project_asset_unnormalized,
)
from .fakes.pdf import (
    pdf_asset,
    pdf_asset_rotated,
    pdf_asset_with_entities,
    pdf_asset_with_fragments,
    pdf_project,
    pdf_project_asset_unnormalized,
    rectangle,
)
from .fakes.text import text_asset, text_project, text_project_asset_unnormalized
from .fakes.video import video_asset, video_project, video_project_asset_unnormalized

# A copy taken at import, before test_kili_convert_to_pixel_coords_image converts the fake
_IMAGE_ASSET = copy.deepcopy(image_asset)


def test_kili_convert_to_pixel_coords_pdf():
    """Test the conversion of coordinates from normalized to pixel values for PDF files."""
    scaled_asset = convert_to_pixel_coords(pdf_asset, pdf_project, normalized_coordinates=False)
    assert scaled_asset == pdf_project_asset_unnormalized


def _pdf_fragments(asset):
    return [
        entity["annotations"][0]
        for entity in asset["latestLabel"]["jsonResponse"]["OBJECT_DETECTION_JOB"]["annotations"]
    ]


_PAGE_RESOLUTIONS = [
    {"pageNumber": 1, "width": 600, "height": 800, "rotation": 0},
    {"pageNumber": 2, "width": 1000, "height": 2000, "rotation": 0},
]


def test_kili_convert_to_pixel_coords_pdf_scales_each_ring_with_its_own_page():
    """A multi-page entity: each ring with its page's size, boundingPoly with its own pages."""
    asset = pdf_asset_with_entities(
        [
            (
                [
                    rectangle(0.25, 0.75, 0.5, 0.875),
                    rectangle(0.5, 0.75, 0.75, 0.875),
                    rectangle(0.25, 0.125, 0.5, 0.25),
                ],
                [1, 1, 2],
                [rectangle(0.25, 0.75, 0.75, 0.875), rectangle(0.25, 0.125, 0.5, 0.25)],
                [1, 2],
            )
        ],
        _PAGE_RESOLUTIONS,
    )

    convert_to_pixel_coords(asset, pdf_project)

    [fragment] = _pdf_fragments(asset)
    assert fragment["polys"][0]["vertices"] == [
        rectangle(150, 600, 300, 700),
        rectangle(300, 600, 450, 700),
        rectangle(250, 250, 500, 500),
    ]
    assert fragment["boundingPoly"][0]["vertices"] == [
        rectangle(150, 600, 450, 700),
        rectangle(250, 250, 500, 500),
    ]


def test_kili_convert_to_pixel_coords_pdf_without_page_resolutions():
    """A PDF nobody opened has no page sizes: its polygons cannot be scaled."""
    asset = pdf_asset_with_entities(
        [([rectangle(0.25, 0.75, 0.5, 0.875)], [1], [rectangle(0.25, 0.75, 0.5, 0.875)], [1])],
        None,
    )

    with pytest.raises(MissingPageSizesError, match=r"size of page\(s\) 1,") as raised:
        convert_to_pixel_coords(asset, pdf_project)

    assert raised.value.page_numbers == [1]
    assert isinstance(raised.value, NotCompatibleOptions)


@pytest.mark.parametrize(
    ("entity", "unsized_pages"),
    [
        (([rectangle(0.25, 0.125, 0.5, 0.25)], [2], [rectangle(0.25, 0.125, 0.5, 0.25)], [2]), [2]),
        (
            (
                [rectangle(0.25, 0.75, 0.5, 0.875), rectangle(0.25, 0.125, 0.5, 0.25)],
                [1, 2],
                [rectangle(0.25, 0.75, 0.5, 0.875), rectangle(0.25, 0.125, 0.5, 0.25)],
                [1, 2],
            ),
            [2],
        ),
        (
            (
                [rectangle(0.25, 0.75, 0.5, 0.875), rectangle(0.25, 0.125, 0.5, 0.25)],
                [2, 3],
                [rectangle(0.25, 0.75, 0.5, 0.875)],
                [1],
            ),
            [2, 3],
        ),
    ],
    ids=["on-page-2", "on-pages-1-and-2", "polys-on-pages-2-and-3"],
)
def test_kili_convert_to_pixel_coords_pdf_on_a_page_without_size(entity, unsized_pages):
    """A polygon on a page without a size raises, naming every such page of the annotation."""
    asset = pdf_asset_with_entities([entity], _PAGE_RESOLUTIONS[:1])

    with pytest.raises(MissingPageSizesError) as raised:
        convert_to_pixel_coords(asset, pdf_project)

    assert raised.value.page_numbers == unsized_pages


def test_kili_convert_to_pixel_coords_pdf_on_sized_pages_of_a_partly_sized_asset():
    """Only page 1 has a size: a polygon on page 1 is scaled."""
    asset = pdf_asset_with_entities(
        [([rectangle(0.25, 0.75, 0.5, 0.875)], [1], [rectangle(0.25, 0.75, 0.5, 0.875)], [1])],
        _PAGE_RESOLUTIONS[:1],
    )

    convert_to_pixel_coords(asset, pdf_project)

    [fragment] = _pdf_fragments(asset)
    assert fragment["polys"][0]["vertices"] == [rectangle(150, 600, 300, 700)]
    assert fragment["boundingPoly"][0]["vertices"] == [rectangle(150, 600, 300, 700)]


def test_kili_convert_to_pixel_coords_pdf_polygon_with_no_ring_needs_no_size():
    """An empty polygon has no vertex to scale: it needs no page size."""
    asset = pdf_asset_with_fragments(
        [
            {
                "boundingPoly": [{"normalizedVertices": []}],
                "pageNumberArray": [],
                "polys": [{"normalizedVertices": []}],
            }
        ],
        None,
    )

    convert_to_pixel_coords(asset, pdf_project)

    [fragment] = _pdf_fragments(asset)
    assert fragment["polys"][0]["vertices"] == []
    assert fragment["boundingPoly"][0]["vertices"] == []


def test_kili_convert_to_pixel_coords_pdf_in_normalized_coordinates_needs_no_page_size():
    """normalized_coordinates=True keeps a PDF's normalized vertices alone: no page size asked."""
    asset = pdf_asset_with_entities(
        [([rectangle(0.25, 0.125, 0.5, 0.25)], [2], [rectangle(0.25, 0.125, 0.5, 0.25)], [2])],
        None,
    )

    convert_to_pixel_coords(asset, pdf_project, normalized_coordinates=True)

    [fragment] = _pdf_fragments(asset)
    assert fragment["polys"] == [{"normalizedVertices": [rectangle(0.25, 0.125, 0.5, 0.25)]}]
    assert fragment["boundingPoly"] == [{"normalizedVertices": [rectangle(0.25, 0.125, 0.5, 0.25)]}]


def test_kili_convert_to_pixel_coords_pdf_older_fragments():
    """Older fragments: one flat ring per polygon, a scalar pageNumber, a short page array, no
    boundingPolyPageNumberArray, or no ring at all."""
    on_page_1 = rectangle(0.25, 0.75, 0.5, 0.875)
    on_page_2 = rectangle(0.25, 0.125, 0.5, 0.25)
    asset = pdf_asset_with_fragments(
        [
            {
                "boundingPoly": [
                    {"normalizedVertices": on_page_1},
                    {"normalizedVertices": on_page_2},
                ],
                "pageNumberArray": [1, 2],
                "polys": [{"normalizedVertices": on_page_1}, {"normalizedVertices": on_page_2}],
            },
            {
                "boundingPoly": [{"normalizedVertices": [on_page_2]}],
                "pageNumber": 2,
                "polys": [{"normalizedVertices": [on_page_2]}],
            },
            {
                "boundingPoly": [{"normalizedVertices": [on_page_1]}],
                "polys": [{"normalizedVertices": [on_page_1, on_page_1]}],
                "pageNumberArray": [2],
            },
            {
                "boundingPoly": [{"normalizedVertices": []}],
                "pageNumberArray": [],
                "polys": [{"normalizedVertices": []}],
            },
        ],
        _PAGE_RESOLUTIONS,
    )

    convert_to_pixel_coords(asset, pdf_project)

    one_ring_per_polygon, scalar_page_number, short_page_array, no_ring = _pdf_fragments(asset)
    for key in ("polys", "boundingPoly"):
        assert [polygon["vertices"] for polygon in one_ring_per_polygon[key]] == [
            rectangle(150, 600, 300, 700),
            rectangle(250, 250, 500, 500),
        ]
        assert no_ring[key][0]["vertices"] == []
    assert scalar_page_number["polys"][0]["vertices"] == [rectangle(250, 250, 500, 500)]
    assert short_page_array["polys"][0]["vertices"] == [
        rectangle(250, 1500, 500, 1750),
        rectangle(150, 600, 300, 700),
    ]
    assert short_page_array["boundingPoly"][0]["vertices"] == [rectangle(250, 1500, 500, 1750)]


def test_kili_convert_to_pixel_coords_pdf_fragments_with_polys_or_boundingpoly_alone():
    """The oldest fragments may hold only one of polys and boundingPoly: it gets its vertices,
    and a page without a size is reported as for the others."""
    on_page_2 = rectangle(0.25, 0.125, 0.5, 0.25)
    fragments = [
        {"pageNumber": 2, "polys": [{"normalizedVertices": [on_page_2]}]},
        {"boundingPoly": [{"normalizedVertices": [on_page_2]}], "pageNumberArray": [2]},
    ]
    asset = pdf_asset_with_fragments(copy.deepcopy(fragments), _PAGE_RESOLUTIONS)

    convert_to_pixel_coords(asset, pdf_project)

    polys_alone, bounding_poly_alone = _pdf_fragments(asset)
    assert polys_alone["polys"][0]["vertices"] == [rectangle(250, 250, 500, 500)]
    assert bounding_poly_alone["boundingPoly"][0]["vertices"] == [rectangle(250, 250, 500, 500)]
    with pytest.raises(MissingPageSizesError) as raised:
        convert_to_pixel_coords(
            pdf_asset_with_fragments(fragments, _PAGE_RESOLUTIONS[:1]), pdf_project
        )
    assert raised.value.page_numbers == [2]


def test_kili_convert_to_pixel_coords_text():
    """Test the conversion of coordinates from normalized to pixel values for PDF files."""
    scaled_asset = convert_to_pixel_coords(text_asset, text_project, normalized_coordinates=False)
    assert scaled_asset == text_project_asset_unnormalized


def test_kili_convert_to_pixel_coords_pdf_rotated_throw_error():
    """Test the conversion of coordinates from normalized to pixel values for PDF files raises error if rotated."""
    with pytest.raises(NotCompatibleOptions, match="PDF labels cannot be rotated"):
        convert_to_pixel_coords(pdf_asset_rotated, pdf_project, normalized_coordinates=False)


def test_kili_convert_to_pixel_coords_image():
    """Test the conversion of coordinates from normalized to pixel values for image files."""
    scaled_asset = convert_to_pixel_coords(image_asset, image_project, normalized_coordinates=False)
    assert scaled_asset == image_project_asset_unnormalized


def test_kili_convert_to_pixel_coords_image_with_normalized_coordinates():
    """Test the conversion of coordinates from normalized to pixel values for image files."""
    scaled_asset = convert_to_pixel_coords(
        copy.deepcopy(_IMAGE_ASSET), image_project, normalized_coordinates=True
    )
    assert scaled_asset == image_project_asset_normalized


def test_kili_convert_to_pixel_coords_video():
    """Test the conversion of coordinates from normalized to pixel values for video files."""
    scaled_asset = convert_to_pixel_coords(video_asset, video_project, normalized_coordinates=False)
    assert scaled_asset == video_project_asset_unnormalized


@pytest.mark.parametrize(
    ("asset", "project"),
    [(image_asset, image_project), (video_asset, video_project)],
    ids=["image", "video"],
)
@pytest.mark.parametrize("resolution", [None, "missing"])
def test_kili_convert_to_pixel_coords_without_resolution_raises(asset, project, resolution):
    """An image or a video nobody opened may have no resolution: its shapes cannot be scaled."""
    asset = _without_resolution(asset, resolution)

    with pytest.raises(MissingResolutionError, match="update_properties_in_assets") as raised:
        convert_to_pixel_coords(asset, project, normalized_coordinates=False)

    assert isinstance(raised.value, MissingAssetSizeError)
    assert isinstance(raised.value, NotCompatibleOptions)


def test_kili_convert_to_pixel_coords_without_resolution_and_no_shape_needs_none():
    """An image label with no object detection annotation has nothing to scale."""
    asset = _without_resolution(image_asset, None)
    asset["latestLabel"]["jsonResponse"] = {"CLASSIFICATION_JOB": {"categories": [{"name": "A"}]}}

    convert_to_pixel_coords(asset, image_project, normalized_coordinates=False)

    assert asset["latestLabel"]["jsonResponse"] == {
        "CLASSIFICATION_JOB": {"categories": [{"name": "A"}]}
    }


@pytest.mark.parametrize(
    ("asset", "project"),
    # copies taken at import, before other tests convert the fakes in place
    [(copy.deepcopy(image_asset), image_project), (copy.deepcopy(video_asset), video_project)],
    ids=["image", "video"],
)
def test_kili_convert_to_pixel_coords_in_normalized_coordinates_needs_no_resolution(asset, project):
    """normalized_coordinates=True exports an asset without a resolution, normalized only."""
    asset = _without_resolution(asset, None)
    expected = copy.deepcopy(asset)

    convert_to_pixel_coords(asset, project, normalized_coordinates=True)

    assert asset == expected


@pytest.mark.parametrize("input_type", ["IMAGE", "VIDEO"])
def test_kili_convert_to_pixel_coords_in_normalized_coordinates_adds_no_pixel_values(input_type):
    """normalized_coordinates=True gives no shape pixel values, even with a stored resolution:
    points, lines and pose points are left as they are, as boxes are."""
    asset = copy.deepcopy(_IMAGE_ASSET)
    if input_type == "VIDEO":
        asset["latestLabel"]["jsonResponse"] = {"0": asset["latestLabel"]["jsonResponse"]}

    convert_to_pixel_coords(
        asset, {**image_project, "inputType": input_type}, normalized_coordinates=True
    )

    assert asset["resolution"]
    assert not _pixel_values(asset["latestLabel"]["jsonResponse"])


def _pixel_values(value):
    """The pixel value keys anywhere in a jsonResponse."""
    if isinstance(value, dict):
        return [key for key in value if key in ("vertices", "pointPixels", "polylinePixels")] + [
            key for item in value.values() for key in _pixel_values(item)
        ]
    if isinstance(value, list):
        return [key for item in value for key in _pixel_values(item)]
    return []


# A copy taken at import, before test_kili_convert_to_pixel_coords_image_rotated converts the fake
_IMAGE_ASSET_ROTATED = copy.deepcopy(image_asset_rotated)


def test_kili_convert_to_pixel_coords_in_normalized_coordinates_unrotates_without_resolution():
    """normalized_coordinates=True unrotates a rotated image's boxes, with or without its
    resolution."""
    sized = convert_to_pixel_coords(
        copy.deepcopy(_IMAGE_ASSET_ROTATED), image_project, normalized_coordinates=True
    )
    unsized = convert_to_pixel_coords(
        _without_resolution(_IMAGE_ASSET_ROTATED, None), image_project, normalized_coordinates=True
    )

    def boxes(asset):
        return [
            annotation["boundingPoly"]
            for annotation in asset["latestLabel"]["jsonResponse"]["OBJECT_DETECTION_JOB"][
                "annotations"
            ]
            if "boundingPoly" in annotation
        ]

    assert boxes(unsized) == boxes(sized)
    assert boxes(unsized) != boxes(_IMAGE_ASSET_ROTATED)


def _without_resolution(asset, resolution):
    asset = copy.deepcopy(asset)
    if resolution == "missing":
        del asset["resolution"]
    else:
        asset["resolution"] = resolution
    return asset


def test_kili_convert_to_pixel_coords_image_rotated():
    """Test the conversion of coordinates from normalized to pixel values for rotated image files."""
    scaled_asset = convert_to_pixel_coords(
        image_asset_rotated, image_project, normalized_coordinates=False
    )
    assert scaled_asset == image_rotated_project_asset_unnormalized


def test_patch_label_json_response_llm_classic_annotations():
    """Test rebuilding the jsonResponse from annotations for LLM projects.

    LLM projects are the only ones that still rebuild their jsonResponse
    client-side (classification, transcription, comparison, ranking and their
    child jobs). Every other project type is served via jsonResponseUrl.
    """
    json_interface = {
        "jobs": {
            "CLASS_JOB": {"mlTask": "CLASSIFICATION"},
            "CHILD_TRANSCRIPTION": {"mlTask": "TRANSCRIPTION"},
            "TRANSCRIPTION_JOB": {"mlTask": "TRANSCRIPTION"},
        }
    }
    annotations = [
        {
            "__typename": "ClassificationAnnotation",
            "job": "CLASS_JOB",
            "path": [],
            "id": "parent",
            "annotationValue": {"categories": ["A"]},
        },
        {
            "__typename": "TranscriptionAnnotation",
            "job": "CHILD_TRANSCRIPTION",
            "path": [["parent", "A"]],
            "id": "child",
            "annotationValue": {"text": "child text"},
        },
        {
            "__typename": "TranscriptionAnnotation",
            "job": "TRANSCRIPTION_JOB",
            "path": [],
            "id": "flat",
            "annotationValue": {"text": "hello"},
        },
    ]
    label = {"jsonResponse": {}}

    converter = AnnotationsToJsonResponseConverter(
        json_interface=json_interface,
        project_input_type="LLM_STATIC",
    )
    converter.patch_label_json_response(None, label, annotations)

    assert label["jsonResponse"] == {
        "CLASS_JOB": {
            "categories": [
                {"name": "A", "children": {"CHILD_TRANSCRIPTION": {"text": "child text"}}}
            ]
        },
        "TRANSCRIPTION_JOB": {"text": "hello"},
    }


def test_patch_label_json_response_non_llm_is_noop():
    """Non-LLM projects are served via jsonResponseUrl, so no client-side rebuild happens."""
    label = {"jsonResponse": {"EXISTING_JOB": {"text": "kept"}}}
    converter = AnnotationsToJsonResponseConverter(
        json_interface={"jobs": {"SOME_JOB": {}}},
        project_input_type="VIDEO",
    )
    converter.patch_label_json_response(None, label, [])

    assert label["jsonResponse"] == {"EXISTING_JOB": {"text": "kept"}}
