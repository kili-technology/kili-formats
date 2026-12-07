from typing import Dict, List, Tuple

from kili_formats.exceptions import MissingPageSizesError, NotCompatibleOptions
from kili_formats.media.common import scale_all_vertices

# A polygon, its rings each with the page it lies on, and whether its normalizedVertices is a
# single ring rather than a list of rings
PagedPolygon = Tuple[Dict, List[Tuple[List[Dict], int]], bool]


def scale_normalized_vertices_pdf_annotation(annotation: Dict, asset: Dict, **kwargs) -> None:
    """Scale normalized vertices of a PDF annotation.

    PDF annotations are different from image annotations because the asset width/height can vary.

    PDF only have BBox detection, so we only scale the boundingPoly and polys keys.
    A polygon on a page whose size the asset does not hold raises MissingPageSizesError; with
    normalized_vertices, the annotation is left as it is and needs no page size.
    """
    is_label_rotated = kwargs.get("is_label_rotated", False)

    if is_label_rotated:
        raise NotCompatibleOptions("PDF labels cannot be rotated")

    if kwargs.get("normalized_vertices"):
        return

    if "annotations" in annotation:
        # pdf annotations have two layers of "annotations"
        # https://docs.kili-technology.com/reference/export-object-entity-detection-and-relation#ner-in-pdfs
        for ann in annotation["annotations"]:
            scale_normalized_vertices_pdf_annotation(ann, asset, **kwargs)

    # The k-th ring of polys[0].normalizedVertices is on page pageNumberArray[k], else on the
    # oldest labels' scalar pageNumber, else on page 1, as the backend reads it;
    # boundingPoly pairs its rings with boundingPolyPageNumberArray the same way. The oldest
    # labels may hold only one of polys and boundingPoly.
    if "polys" in annotation or "boundingPoly" in annotation:
        page_sizes = {
            page_resolution["pageNumber"]: (page_resolution["width"], page_resolution["height"])
            for page_resolution in asset.get("pageResolutions") or []
        }
        page_numbers = annotation.get("pageNumberArray") or []
        default_page = annotation.get("pageNumber") or 1
        polygons = [
            *_paged_polygons(annotation.get("polys") or [], page_numbers, default_page),
            *_paged_polygons(
                annotation.get("boundingPoly") or [],
                annotation.get("boundingPolyPageNumberArray") or page_numbers,
                default_page,
            ),
        ]
        unsized_pages = sorted(
            {
                page
                for _, rings, _ in polygons
                for ring, page in rings
                if ring and page not in page_sizes
            }
        )
        if unsized_pages:
            raise MissingPageSizesError(unsized_pages)
        for polygon, rings, is_single_ring in polygons:
            vertices = [
                scale_all_vertices(ring, width=page_sizes[page][0], height=page_sizes[page][1])
                if ring
                else []
                for ring, page in rings
            ]
            polygon["vertices"] = vertices[0] if is_single_ring else vertices


def _paged_polygons(
    polygons: List[Dict], page_numbers: List[int], default_page: int
) -> List[PagedPolygon]:
    """Each polygon with its rings, each ring paired with its page.

    A polygon's normalizedVertices is a list of rings, or a single ring. Rings are paired with
    page_numbers by index, across the polygons; a ring past its end is on default_page.
    """
    paged = []
    ring_index = 0
    for polygon in polygons:
        normalized_vertices = polygon["normalizedVertices"]
        is_single_ring = not normalized_vertices or isinstance(normalized_vertices[0], dict)
        rings = [normalized_vertices] if is_single_ring else normalized_vertices
        pages = [
            page_numbers[index] if index < len(page_numbers) else default_page
            for index in range(ring_index, ring_index + len(rings))
        ]
        ring_index += len(rings)
        paged.append((polygon, list(zip(rings, pages)), is_single_ring))
    return paged
