from typing import Dict

from kili_formats.exceptions import MissingResolutionError
from kili_formats.media.common import get_asset_dimensions, scale_all_vertices
from kili_formats.tool.base import reverse_rotation_vertices


def scale_normalized_vertices_image_video_annotation(
    annotation: Dict, asset: Dict, **kwargs
) -> None:
    """Scale normalized vertices of an image/video object detection annotation.

    In pixel coordinates (normalized_vertices falsy), an asset without a resolution raises
    MissingResolutionError. In normalized coordinates no shape gets pixel values, so no
    resolution is needed: boxes and polygons are only unrotated, the other shapes left as they are.
    """
    rotation = kwargs.get("rotation", 0)
    normalized_vertices = kwargs.get("normalized_vertices", True)

    if normalized_vertices:
        # bbox, segmentation, polygons
        if "boundingPoly" in annotation:
            annotation["boundingPoly"] = [
                {
                    "normalizedVertices": reverse_rotation_vertices(
                        norm_vertices_dict["normalizedVertices"], rotation
                    ),
                }
                for norm_vertices_dict in annotation["boundingPoly"]
            ]
        return

    try:
        width, height = get_asset_dimensions(asset)
    except (KeyError, TypeError) as error:
        raise MissingResolutionError() from error

    if "boundingPoly" in annotation:
        annotation["boundingPoly"] = [
            {
                "normalizedVertices": reverse_rotation_vertices(
                    norm_vertices_dict["normalizedVertices"], rotation
                ),
                "vertices": scale_all_vertices(
                    reverse_rotation_vertices(norm_vertices_dict["normalizedVertices"], rotation),
                    width=width,
                    height=height,
                ),
            }
            for norm_vertices_dict in annotation["boundingPoly"]
        ]
    # point jobs
    if "point" in annotation:
        annotation["pointPixels"] = scale_all_vertices(
            annotation["point"], width=width, height=height
        )

    # line, vector jobs
    if "polyline" in annotation:
        annotation["polylinePixels"] = scale_all_vertices(
            annotation["polyline"], width=width, height=height
        )

    # pose estimation jobs
    if "points" in annotation:
        for point_dict in annotation["points"]:
            if "point" in point_dict:
                point_dict["pointPixels"] = scale_all_vertices(
                    point_dict["point"], width=width, height=height
                )
