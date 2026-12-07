"""Export-related exceptions."""

from typing import List


class DownloadError(Exception):
    """Exception thrown when the contents cannot be downloaded."""


class NoCompatibleJobError(Exception):
    """Exception thrown when there is no job compatible with the format."""


class NotCompatibleOptions(ValueError):
    """Exception thrown when export options are not compatible with the format."""


class MissingAssetSizeError(NotCompatibleOptions):
    """Exception thrown when an asset's labels cannot be converted to pixel coordinates because the
    asset does not hold its size: a PDF's page sizes, an image's or a video's resolution."""


class MissingPageSizesError(MissingAssetSizeError):
    """Exception thrown when a PDF label lies on pages whose size the asset does not hold.

    The app stores a PDF's page sizes when the asset is first opened in it, so an asset labelled
    without being opened (predictions imported, labels sent through the SDK) has none: its pixel
    coordinates cannot be computed.
    """

    def __init__(self, page_numbers: List[int]) -> None:
        self.page_numbers = page_numbers
        super().__init__(
            "PDF labels export with absolute coordinates requires the size of page(s)"
            f" {', '.join(map(str, page_numbers))}, which the asset does not hold. Open the asset"
            " once in Kili, or set its page sizes with"
            " `kili.update_properties_in_assets(page_resolutions_array=...)`, then export again."
        )


class MissingResolutionError(MissingAssetSizeError):
    """Exception thrown when an image or video label is converted to pixel coordinates and the
    asset does not hold its resolution.

    The app stores an asset's resolution when it is first opened in it, so an asset labelled
    without being opened (predictions imported, labels sent through the SDK) may have none.
    """

    def __init__(self) -> None:
        super().__init__(
            "Image and video labels export with absolute coordinates requires the asset's"
            " resolution, which the asset does not hold. Open the asset once in Kili, or set its"
            " resolution with `kili.update_properties_in_assets(resolution_array=...)`, then export"
            " again."
        )


class NotCompatibleInputType(ValueError):
    """Exception thrown when project input type is not compatible with the export format."""


class NotExportableAssetError(ValueError):
    """Exception thrown when the assets can't be exported."""


class GeoJsonConversionError(Exception):
    """Exception thrown when the an annotation cannot be converted to GeoJson."""


class UnidentifiedImageError(Exception):
    """Exception thrown when a file cannot be recognised as an image."""
