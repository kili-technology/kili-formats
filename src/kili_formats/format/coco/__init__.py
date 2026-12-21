import time
import warnings
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Collection, Dict, List, Optional, Tuple

from kili_formats.media.image import get_frame_dimensions, get_image_dimensions
from kili_formats.media.video import cut_video, get_video_dimensions
from kili_formats.tool.base import bridge_holes, reverse_rotation_vertices
from kili_formats.tool.naming import frame_indexes, frame_name, safe_path
from kili_formats.types import Job

from .types import (
    CocoAnnotation,
    CocoAnnotationModifier,
    CocoCategory,
    CocoFormat,
    CocoImage,
)

if TYPE_CHECKING:
    import numpy as np
    from shapely.geometry import Polygon
    from shapely.validation import make_valid

coco_installed = True
try:
    import numpy as np
    from shapely.geometry import Polygon
    from shapely.validation import make_valid
except ImportError:
    coco_installed = False

DATA_SUBDIR = "data"


# pylint: disable=too-many-arguments
def convert_from_kili_to_coco_format(
    jobs: Dict[str, Job],
    assets: List[Dict],
    title: str,
    project_input_type: str,
    annotation_modifier: Optional[CocoAnnotationModifier],
    merged: bool,
) -> CocoFormat:
    """Creates the following structure on the disk.

    <dataset_dir>/
        data/
            <filename0>.<ext>
            <filename1>.<ext>
            ...
        labels.json.

    We iterate on the assets and create a coco format for each asset.

    Note: the jobs should only contains elligible jobs.

    An annotation whose class its job no longer has (deleted from the ontology, or renamed since it
    was made) is left out, and a `UserWarning` counts them by job and class.
    """
    if not coco_installed:
        raise ImportError("Install with `pip install kili-formats[coco]` to use this feature.")
    infos_coco = {
        "year": time.strftime("%Y"),
        "version": "1.0",
        "description": f"{title} - Exported from Kili Python Client",
        "contributor": "Kili Technology",
        "url": "https://kili-technology.com",
        "date_created": datetime.now().isoformat(),
    }
    labels_json = CocoFormat(
        info=infos_coco,
        licenses=[],
        categories=[],
        images=[],
        annotations=[],
    )

    # Mapping category - category id
    cat_kili_id_to_coco_id, labels_json["categories"] = _get_coco_categories_with_mapping(
        jobs, merged
    )
    # The annotations left out as their job no longer has their class: job, class, count
    left_out: Dict[str, Counter[str]] = defaultdict(Counter)

    if merged:
        labels_json["images"], labels_json["annotations"] = _get_coco_images_and_annotations(
            jobs,
            assets,
            cat_kili_id_to_coco_id,
            project_input_type,
            annotation_modifier,
            is_single_job=False,
            left_out=left_out,
        )

    else:  # split case
        for job_name, job in jobs.items():
            labels_json["images"], labels_json["annotations"] = _get_coco_images_and_annotations(
                {job_name: job},
                assets,
                cat_kili_id_to_coco_id,
                project_input_type,
                annotation_modifier,
                is_single_job=True,
                left_out=left_out,
            )

    if any(left_out.values()):
        _warn_left_out(left_out)
    return labels_json


def _warn_left_out(left_out: Dict[str, Counter[str]]) -> None:
    classes = ", ".join(
        f"{job_name}/{category or '(no class)'} ({count})"
        for job_name, counts in sorted(left_out.items())
        for category, count in sorted(counts.items())
    )
    total = sum(sum(counts.values()) for counts in left_out.values())
    warnings.warn(
        f"{total} annotation(s) left out of the COCO export, as their job no longer has their"
        f" class: {classes}. A class deleted from the ontology, or renamed since they were made"
        " (a rename gives the class a new key): add the class back under that key to export them.",
        stacklevel=3,
    )


def _get_coco_categories_with_mapping(
    jobs: Dict[str, Job], merged: bool
) -> Tuple[Dict[str, Dict[str, int]], List[CocoCategory]]:
    """_get_coco_categories_with_mapping.

    Get the mapping between a category name in Kili of a given job and the COCO category id, and
    also return the list of COCO categories.
    """
    if merged:
        mapping_cat_name_cat_kili_id: Dict[str, str] = {}
        cat_kili_id_to_coco_id: Dict[str, Dict[str, int]] = {}
        id_offset = 0
        for job_name, job in sorted(jobs.items(), key=lambda x: x[0]):
            content = dict(job["content"])
            job_cats: Dict[str, Any] = content["categories"]
            mapping_cat_name_cat_kili_id = {
                "/".join([job_name, cat["name"]]): cat_id for cat_id, cat in job_cats.items()
            }

            cat_kili_ids = sorted(mapping_cat_name_cat_kili_id.values())
            cat_kili_id_to_coco_id[job_name] = {
                str(category_id): i + id_offset for i, category_id in enumerate(cat_kili_ids)
            }
            id_offset += len(cat_kili_ids)

    else:
        assert (
            len(list(jobs.values())) == 1
        ), "When this method is called with merged = False, the jobs should only contain 1 job"
        job_name = next(iter(jobs.keys()))
        cats = next(iter(jobs.values()))["content"]["categories"]
        mapping_cat_name_cat_kili_id = {cat["name"]: cat_id for cat_id, cat in cats.items()}
        cat_kili_ids = list(mapping_cat_name_cat_kili_id.values())
        cat_kili_id_to_coco_id = {
            job_name: {str(category_id): i for i, category_id in enumerate(cat_kili_ids)}
        }

    return cat_kili_id_to_coco_id, _get_coco_categories(cat_kili_id_to_coco_id, merged)


# pylint: disable=too-many-locals
def _get_coco_images_and_annotations(
    jobs: Dict[str, Job],
    assets: List[Dict],
    cat_kili_id_to_coco_id: Dict[str, Dict[str, int]],
    project_input_type: str,
    annotation_modifier: Optional[CocoAnnotationModifier],
    is_single_job: bool,
    left_out: Dict[str, Counter[str]],
) -> Tuple[List[CocoImage], List[CocoAnnotation]]:
    if project_input_type == "IMAGE":
        return _get_images_and_annotation_for_images(
            jobs, assets, cat_kili_id_to_coco_id, annotation_modifier, is_single_job, left_out
        )

    if project_input_type == "VIDEO":
        return _get_images_and_annotation_for_videos(
            jobs, assets, cat_kili_id_to_coco_id, annotation_modifier, is_single_job, left_out
        )

    raise NotImplementedError(f"No conversion to COCO possible for input type {project_input_type}")


def _get_images_and_annotation_for_images(
    jobs: Dict[str, Job],
    assets: List[Dict],
    cat_kili_id_to_coco_id: Dict[str, Dict[str, int]],
    annotation_modifier: Optional[CocoAnnotationModifier],
    is_single_job: bool,
    left_out: Dict[str, Counter[str]],
) -> Tuple[List[CocoImage], List[CocoAnnotation]]:
    coco_images = []
    coco_annotations = []
    annotation_offset = 0

    for asset_i, asset in enumerate(assets):
        width, height = get_image_dimensions(asset)
        if Path(asset["content"]).is_file():
            filename = DATA_SUBDIR + "/" + _data_path(Path(asset["content"]), asset["externalId"])
        else:
            filename = DATA_SUBDIR + "/" + safe_path(asset["externalId"])
        coco_image = CocoImage(
            id=asset_i,
            license=0,
            file_name=filename,
            height=height,
            width=width,
            date_captured=None,
        )
        rotation_val = 0
        if "ROTATION_JOB" in asset["latestLabel"]["jsonResponse"]:
            rotation_val = asset["latestLabel"]["jsonResponse"]["ROTATION_JOB"]["rotation"]
        coco_images.append(coco_image)
        if is_single_job:
            assert len(list(jobs.keys())) == 1
            job_name = next(iter(jobs.keys()))

            if job_name not in asset["latestLabel"]["jsonResponse"]:
                coco_img_annotations = []
                # annotation offset is unchanged
            else:
                coco_img_annotations, annotation_offset = _get_coco_image_annotations(
                    asset["latestLabel"]["jsonResponse"][job_name]["annotations"],
                    jobs[job_name]["content"]["categories"],
                    cat_kili_id_to_coco_id[job_name],
                    annotation_offset,
                    coco_image,
                    annotation_modifier=annotation_modifier,
                    rotation=rotation_val,
                    left_out=left_out[job_name],
                )
            coco_annotations.extend(coco_img_annotations)
        else:
            for job_name in jobs:
                if job_name not in asset["latestLabel"]["jsonResponse"]:
                    continue
                    # annotation offset is unchanged

                coco_img_annotations, annotation_offset = _get_coco_image_annotations(
                    asset["latestLabel"]["jsonResponse"][job_name]["annotations"],
                    jobs[job_name]["content"]["categories"],
                    cat_kili_id_to_coco_id[job_name],
                    annotation_offset,
                    coco_image,
                    annotation_modifier=annotation_modifier,
                    rotation=rotation_val,
                    left_out=left_out[job_name],
                )
                coco_annotations.extend(coco_img_annotations)
    return coco_images, coco_annotations


def _get_images_and_annotation_for_videos(
    jobs: Dict[str, Job],
    assets: List[Dict],
    cat_kili_id_to_coco_id: Dict[str, Dict[str, int]],
    annotation_modifier: Optional[CocoAnnotationModifier],
    is_single_job: bool,
    left_out: Dict[str, Counter[str]],
) -> Tuple[List[CocoImage], List[CocoAnnotation]]:
    coco_images = []
    coco_annotations = []
    annotation_offset = 0
    # Every frame of every video is an image of its own, numbered across the videos
    image_id = len(assets)

    # A native video is cut once, whichever labels of it the assets hold
    cut_frames: Dict[str, List[Path]] = {}

    for asset in assets:
        width = height = 0
        # jsonContent with frames
        if (
            isinstance(asset["jsonContent"], list)
            and asset["jsonContent"]
            and Path(asset["jsonContent"][0]).is_file()
        ):
            width, height = get_frame_dimensions(asset)
            frame_files = [
                _data_path(Path(path), asset["externalId"]) for path in asset["jsonContent"]
            ]

        # video with shouldUseNativeVideo set to True (no frames available)
        elif Path(asset["content"]).is_file():
            width, height = get_video_dimensions(asset)
            if asset["content"] not in cut_frames:
                cut_frames[asset["content"]] = cut_video(
                    Path(asset["content"]),
                    asset,
                    0,
                    _data_folder(Path(asset["content"]), asset["externalId"]),
                )
            frame_files = [
                _data_path(path, asset["externalId"]) for path in cut_frames[asset["content"]]
            ]

        else:
            raise FileNotFoundError(f"Could not find frames or video for asset {asset}")

        # Every frame of the label, `assetLevel` aside, the image of the file it was saved as
        label_response = asset["latestLabel"].get("jsonResponse") or {}
        for frame in frame_indexes(label_response):
            json_response = label_response.get(str(frame), label_response.get(frame)) or {}  # type: ignore
            coco_image = CocoImage(
                id=image_id,
                license=0,
                file_name=str(
                    DATA_SUBDIR
                    + "/"
                    + (
                        frame_files[frame]
                        if frame < len(frame_files)
                        else f"{frame_name(asset['externalId'], frame, len(frame_files))}.jpg"
                    )
                ),
                height=height,
                width=width,
                date_captured=None,
            )
            coco_images.append(coco_image)
            image_id += 1
            for job_name in jobs:
                if job_name not in json_response or "annotations" not in json_response[job_name]:
                    continue
                coco_img_annotations, annotation_offset = _get_coco_image_annotations(
                    json_response[job_name]["annotations"],
                    jobs[job_name]["content"]["categories"],
                    cat_kili_id_to_coco_id[job_name],
                    annotation_offset,
                    coco_image,
                    annotation_modifier,
                    left_out=left_out[job_name],
                )
                coco_annotations.extend(coco_img_annotations)

    return coco_images, coco_annotations


def _get_coco_image_annotations(
    annotations_: List[Dict],
    job_categories: Collection[str],
    cat_kili_id_to_coco_id: Dict[str, int],
    annotation_offset: int,
    coco_image: CocoImage,
    annotation_modifier: Optional[CocoAnnotationModifier],
    left_out: Counter[str],
    rotation: int = 0,
) -> Tuple[List[CocoAnnotation], int]:
    """The COCO annotations of a job's annotations on an image, and the last annotation id taken.

    `job_categories` are the categories the job has now, by id: an annotation of any other one (a
    class removed from the ontology since it was labeled) is left out, as the annotations of a
    removed job are, instead of failing the whole export, and counted by class in `left_out`.
    Every annotation takes an id, the ones left out included.
    """
    coco_annotations = []

    annotation_j = annotation_offset

    for annotation in annotations_:  # we do not use enumerate as some annotations may be empty
        annotation_j += 1

        # A point, a line or a pose has no bounding polygon: nothing COCO can write
        bounding_poly = (annotation or {}).get("boundingPoly") or [{}]
        if "normalizedVertices" not in bounding_poly[0]:
            continue
        category = (annotation.get("categories") or [{}])[0].get("name")
        if category not in job_categories:
            left_out[category or ""] += 1
            continue
        area, bbox, polygons = _get_coco_geometry_from_kili_bpoly(
            bounding_poly, coco_image["width"], coco_image["height"], rotation
        )
        if len(polygons[0]) < 6:  # twice the number of vertices
            print("A polygon must contain more than 2 points. Skipping this polygon...")
            continue
        if bbox[2] == 0 and bbox[3] == 0:
            print("An annotation with zero dimensions has been ignored.")
            continue

        coco_annotation = CocoAnnotation(
            id=annotation_j,
            image_id=coco_image["id"],
            category_id=cat_kili_id_to_coco_id[category],
            bbox=bbox,
            # Objects have only one connected part.
            # But a type of object can appear several times on the same image.
            # The limitation of the single connected part comes from Kili.
            segmentation=polygons,
            area=area,
            iscrowd=0,
        )

        if annotation_modifier:
            coco_annotation = annotation_modifier(
                dict(coco_annotation), dict(coco_image), annotation
            )

        coco_annotations.append(coco_annotation)
    return coco_annotations, annotation_j


def _get_coco_geometry_from_kili_bpoly(
    bounding_poly: List[Dict], asset_width: int, asset_height: int, rotation_angle: int
):
    normalized_vertices = bounding_poly[0]["normalizedVertices"]
    vertices_before_rotate = reverse_rotation_vertices(normalized_vertices, rotation_angle)
    p_x = [float(vertice["x"]) * asset_width for vertice in vertices_before_rotate]
    p_y = [float(vertice["y"]) * asset_height for vertice in vertices_before_rotate]
    ring = [(float(x), float(y)) for x, y in zip(p_x, p_y)]
    x_min, y_min = round(min(p_x)), round(min(p_y))
    x_max, y_max = round(max(p_x)), round(max(p_y))
    bbox_width, bbox_height = x_max - x_min, y_max - y_min
    area = round(_get_shoelace_area(p_x, p_y))

    # pycocotools fills an annotation's polygons as one union: each hole is joined to the outline
    # instead, so that one polygon leaves it empty
    holes = []
    if len(bounding_poly) > 1:
        for negative_bounding_poly in bounding_poly[1:]:
            negative_normalized_vertices = negative_bounding_poly["normalizedVertices"]
            negative_vertices_before_rotate = reverse_rotation_vertices(
                negative_normalized_vertices, rotation_angle
            )
            np_x = [
                float(negative_vertice["x"]) * asset_width
                for negative_vertice in negative_vertices_before_rotate
            ]
            np_y = [
                float(negative_vertice["y"]) * asset_height
                for negative_vertice in negative_vertices_before_rotate
            ]
            area -= _get_shoelace_area(np_x, np_y)
            holes.append(list(zip(np_x, np_y)))
    ring = bridge_holes(ring, holes)
    bbox = [int(x_min), int(y_min), int(bbox_width), int(bbox_height)]
    return area, bbox, [[c for vertice in ring for c in vertice]]


def _get_coco_categories(cat_kili_id_to_coco_id, merged) -> List[CocoCategory]:
    categories_coco: List[CocoCategory] = []
    for job_name, mapping in sorted(cat_kili_id_to_coco_id.items(), key=lambda x: x[0]):
        for cat_kili_id, cat_coco_id in sorted(mapping.items(), key=lambda x: x[1]):
            categories_coco.append(
                {
                    "id": cat_coco_id,
                    "name": cat_kili_id if not merged else f"{job_name}/{cat_kili_id}",
                    "supercategory": job_name,
                }
            )

    return categories_coco


def _get_shoelace_area(x: List[float], y: List[float]) -> float:
    """The area a fill of the ring covers. Where the ring crosses or touches itself, it is the
    even-odd rule's, as pycocotools reads it: a loop inside the polygon is left empty, and so is a
    hole joined to the outline by a bridge. A bridge across a gap of the outline closes the gap
    off, which the area then counts."""
    return make_valid(Polygon(np.c_[x, y])).area


def _data_folder(path: Path, external_id: str) -> Path:
    """The folder the media of the asset `external_id` were saved in, from the path of one of them:
    a media named after an external id holding a slash is in its subfolder."""
    folders = safe_path(external_id).split("/")[:-1]
    if folders and list(path.parent.parts[-len(folders) :]) == folders:
        return path.parents[len(folders)]
    return path.parent


def _data_path(path: Path, external_id: str) -> str:
    """The path of an asset's media from the folder it was saved in, as `file_name` gives it."""
    return path.relative_to(_data_folder(path, external_id)).as_posix()
