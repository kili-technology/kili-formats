"""The layout of an export: which jobs a format takes, which labels and frames of an asset it
writes and under which names, no two assets under one, the YOLO datasets with their class and
label files, the ontology versions its labels were made with, and the files beside them.

The export service and the SDK both lay their exports out with these, so that they write the same
files; each only fetches the assets, downloads their media and writes what these return. This
module is public: both import it, so a change to its names or signatures is a versioned one.
"""

import json
import mimetypes
import os
import threading
import unicodedata
from datetime import datetime
from pathlib import PurePosixPath
from typing import (
    Callable,
    Collection,
    Dict,
    List,
    Literal,
    NamedTuple,
    Optional,
    Sequence,
    Set,
    Tuple,
    Union,
)

from kili_formats.exceptions import MissingAssetSizeError, MissingPageSizesError
from kili_formats.format.yolo import (
    convert_from_kili_to_yolo_format,
    get_category_full_name,
)
from kili_formats.tool.naming import frame_indexes, frame_name, safe_path
from kili_formats.types import Job, JobCategory, JobTool, YoloTask

# The formats laid out here, named as the SDK names them. "yolo" is the YOLO format, the
# Ultralytics dataset the Kili app and the SDK export. "yolo_v4" to "yolo_v8" are the SDK's
# deprecated YOLO formats, kept for it until it drops them: "yolo_v8" writes the files of "yolo".
LayoutFormat = Literal["coco", "pascal_voc", "yolo", "yolo_v4", "yolo_v5", "yolo_v7", "yolo_v8"]

# How a YOLO export (and the deprecated YOLO v5, v7 and v8) writes the bounding boxes: "box", the
# upright box around each, for the detect task; "obb", their four corners, for the obb task;
# "polygon", their four corners, in the segment task
YoloBoundingBoxes = Literal["box", "obb", "polygon"]

BOX_TOOLS = (JobTool.RECTANGLE,)
SEGMENT_TOOLS = (JobTool.POLYGON, JobTool.SEMANTIC)
SHAPE_TOOLS = BOX_TOOLS + SEGMENT_TOOLS

# The tools whose jobs each format exports: Pascal VOC and YOLO v4 hold rectangles only
_FORMAT_TOOLS: Dict[str, Tuple[JobTool, ...]] = {
    "coco": SHAPE_TOOLS,
    "pascal_voc": BOX_TOOLS,
    "yolo": SHAPE_TOOLS,
    "yolo_v4": BOX_TOOLS,
    "yolo_v5": SHAPE_TOOLS,
    "yolo_v7": SHAPE_TOOLS,
    "yolo_v8": SHAPE_TOOLS,
}

_BOX_TASKS: Dict[str, YoloTask] = {"box": "detect", "obb": "obb", "polygon": "segment"}

README_FILE = "README.kili.txt"
REMOTE_ASSETS_FILE = "remote_assets.csv"
REMOTE_ASSETS_HEADER = ("external id", "url", "label file")
VIDEO_METADATA_FILE = "video_meta.json"

# The image extensions, as YOLO reads them, and the extension each image content type is saved with
IMAGE_EXTENSIONS = (
    ".avif",
    ".bmp",
    ".dng",
    ".gif",
    ".heic",
    ".heif",
    ".ico",
    ".jp2",
    ".jpeg",
    ".jpg",
    ".mpo",
    ".png",
    ".tif",
    ".tiff",
    ".webp",
)
_IMAGE_TYPE_EXTENSIONS = {
    "image/avif": ".avif",
    "image/bmp": ".bmp",
    "image/gif": ".gif",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "image/jp2": ".jp2",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/pjpeg": ".jpg",
    "image/png": ".png",
    "image/tiff": ".tif",
    "image/vnd.microsoft.icon": ".ico",
    "image/webp": ".webp",
    "image/x-icon": ".ico",
}


def jobs_with_tools(json_interface: Optional[Dict], tools: Sequence[str]) -> Dict[str, Job]:
    """The object detection jobs of the interface with one of `tools`, model jobs left out."""
    return {
        job_id: job
        for job_id, job in ((json_interface or {}).get("jobs") or {}).items()
        if job.get("mlTask") == "OBJECT_DETECTION"
        and any(tool in (job.get("tools") or []) for tool in tools)
        and not job.get("isModel")
    }


def exported_jobs(json_interface: Optional[Dict], label_format: LayoutFormat) -> Dict[str, Job]:
    """The jobs a format exports: the shapes' jobs; the bounding box jobs alone for Pascal VOC and
    YOLO v4."""
    return jobs_with_tools(json_interface, _FORMAT_TOOLS[label_format])


# The fields an asset's labels are fetched in as a list, beside `latestLabel`
_LABEL_LISTS = ("latestLabels", "labels")


def labels_of(asset: Dict) -> List[Dict]:
    """The labels of an asset an export writes, whichever its query fetched: the latest, the latest
    per step or per labeler, or all of them."""
    labels = [asset["latestLabel"]] if asset.get("latestLabel") else []
    for field in _LABEL_LISTS:
        labels += [label for label in asset.get(field) or [] if label is not None]
    return labels


def label_suffix(index: int, count: int) -> str:
    """What the files of an asset's `index`-th label (from 1) of `count` are suffixed with: none
    for a single label."""
    return f"_label{index}" if count > 1 else ""


def _image_extension(name: str) -> str:
    """`name`'s extension when it is an image's, case aside, as YOLO reads it; else empty."""
    suffix = PurePosixPath(name).suffix
    return suffix if suffix.lower() in IMAGE_EXTENSIONS else ""


def one_asset_per_label(asset: Dict) -> List[Dict]:
    """The asset once per label, each copy holding its label as its latest one, its media and
    external id shared: an image is never written twice."""
    labels = labels_of(asset)
    return [
        {
            **{key: value for key, value in asset.items() if key not in _LABEL_LISTS},
            "latestLabel": label,
        }
        for label in labels
    ]


def image_filename(name: str, content_type: Optional[str] = None) -> str:
    """The file name of a downloaded media: `name`, with the extension of its content type unless
    it already has one. An image always ends with an image extension: YOLO reads no other. The name
    stays inside the folder it is written to, whatever its external id."""
    name = safe_path(name)
    suffix = PurePosixPath(name).suffix.lower()
    if suffix in IMAGE_EXTENSIONS:
        return name
    mimetype = (content_type or "").split(";")[0].strip().lower()
    extension = _IMAGE_TYPE_EXTENSIONS.get(mimetype)
    if extension is None and mimetype and mimetype != "application/octet-stream":
        extension = mimetypes.guess_extension(mimetype)
    if suffix and suffix in [extension, *mimetypes.guess_all_extensions(mimetype)]:
        return name
    if mimetype.startswith("image/") or not (suffix and mimetypes.types_map.get(suffix)):
        return f"{name}{extension or ''}"
    return name


# The README's note on the files of a name two assets met, which `ExportNames.readme_notes` lists
NAMED_APART = (
    "Named apart, as files of these assets would have had one name, compared as macOS and Windows"
    " compare names: all but the first were numbered before their extension. Each line gives the"
    " name of an asset's files, with its folder, then its external id."
)


class ExportNames:
    """The names an export gave its assets' files, so that no two assets share one.

    Two assets can map to one name: `photo`, a JPEG, is saved as `photo.jpg` like the asset
    `photo.jpg`, and a YOLO label file drops the image extension, so `photo.jpg` and `photo.png`
    both label `photo.txt`. A name the export already gave is numbered before its extension,
    `photo_2.jpg`, the asset that took it first keeping it; a number may be another asset's own
    name, which is then numbered in turn. Names are compared as macOS and Windows extract them:
    case aside (`case.jpg` and `case.JPG`), in one Unicode form, and as one path.

    An export skips an asset its pages return twice, as they do when another one is labelled
    meanwhile: taken again, it would be written twice, under two names. It builds one `ExportNames`
    for its whole run, and takes from it in its assets' order, never from download threads, so that
    two runs name alike:

    - COCO and Pascal VOC `take` the path each image is saved under, from `image_filename`. COCO
      also takes the path `data/<external id>` an image left at its URL is named after, and lays
      that image out under the name it got.
    - Pascal VOC also takes each XML's path. Once an image is numbered, its asset's XMLs are laid
      out from the image's name, given to `asset_label_files` as the external id: numbered apart,
      an XML could have the name of another asset's image.
    - YOLO takes `take_yolo_name` once per image asset with a label and lays its files out from
      that name; its image is saved under its label file's name, never taken.
    - A path taken for a file the export does not write is given back. A YOLO name stays taken.
    - The README writes `readme_notes`, given the external ids of the assets left out: each file
      of a name two assets met, with its asset's external id, so that a numbered file leads back
      to its asset.

    A video's frames keep the names `frame_name` gives them. A name is never given twice, whichever
    thread asks.
    """

    def __init__(self) -> None:
        # Each name given, as `_name_key` compares it: the file's name, with its folder inside the
        # export's, and its asset's external id
        self._files: Dict[str, Tuple[str, str]] = {}
        # The names given that another asset met: the README lists them
        self._alike: Set[str] = set()
        self._lock = threading.Lock()

    def take(
        self, path: str, external_id: str, exists: Optional[Callable[[str], bool]] = None
    ) -> str:
        """`path`, numbered before its extension (`photo_2.jpg`) while the export already gave it,
        or `exists` finds a file there; given from then on.

        Args:
            path: the file's path, from any folder all of the export's paths share.
            external_id: the external id of the asset the file is of, which the README gives
                beside the file's name when another asset met that name. The folders it holds are
                those the README gives the file in.
            exists: whether a file the export wrote without taking its name is at a path, such as
                `os.path.exists` for a folder a video's frames are written to as well.
        """
        root, extension = os.path.splitext(path)
        with self._lock:
            name, count = path, 1
            while True:
                key = _name_key(name)
                if key in self._files:
                    self._alike.add(key)
                elif exists is None or not exists(name):
                    break
                count += 1
                name = f"{root}_{count}{extension}"
            folder = PurePosixPath(safe_path(external_id)).parent
            self._files[key] = (str(folder / os.path.basename(name)), external_id)
            if name != path:
                self._alike.add(key)
            return name

    def take_yolo_name(self, external_id: str, label_count: int = 1) -> str:
        """The name an image asset of `label_count` labels lays its YOLO files out from, in place
        of its external id (`asset_label_files`): its external id, or once the export gave its
        name or one of its label files' names, image extension aside, its name numbered before its
        image extension (`photo_2.png`). YOLO pairs an image with the label file of its name, image
        extension aside. An asset with no label writes no file and takes no name."""
        if label_count < 1:
            return external_id
        name = safe_path(external_id)
        extension = _image_extension(name)
        stem = name[: -len(extension)] if extension else name
        with self._lock:
            unique, count = stem, 1
            while met := _yolo_keys(unique, label_count) & self._files.keys():
                self._alike.update(met)
                count += 1
                unique = f"{stem}_{count}"
            for key in _yolo_keys(unique, label_count):
                self._files[key] = (f"{unique}{extension}", external_id)
            if unique != stem:
                self._alike.add(_name_key(unique))
        return external_id if unique == stem else f"{unique}{extension}"

    def give_back(self, path: str) -> None:
        """Frees a path `take` gave, for a file the export did not write: a later asset named alike
        then keeps its plain name, and the README does not list it. Not for a name
        `take_yolo_name` gave, held without its image extension and with its label files'."""
        with self._lock:
            self._files.pop(_name_key(path), None)
            self._alike.discard(_name_key(path))

    def readme_notes(self, left_out: Collection[str] = ()) -> List[str]:
        """The README's note on the names two assets met: each file of one on a line, with its
        folder and its asset's external id; none when no two assets met.

        Args:
            left_out: the external ids of the assets the export left out, whose files are not in
                it: their lines are left out too.
        """
        with self._lock:
            files = {self._files[key] for key in self._alike}
        files = {file for file in files if file[1] not in left_out}
        if not files:
            return []
        lines = sorted(files, key=lambda file: (_name_key(file[0]), file[1]))
        return [
            NAMED_APART
            + "\n"
            + "\n".join(f"- {name}: {external_id}" for name, external_id in lines)
        ]


def _name_key(name: str) -> str:
    """`name` as macOS and Windows tell files apart: case aside, in one Unicode form, as one
    path."""
    return unicodedata.normalize("NFC", os.path.normpath(name)).casefold()


def _yolo_keys(name: str, label_count: int) -> Set[str]:
    """The names an image asset named `name` (image extension aside) holds in a YOLO export: its
    own, and its label files' when it has several labels."""
    return {
        _name_key(f"{name}{label_suffix(index, label_count)}")
        for index in range(1, label_count + 1)
    } | {_name_key(name)}


def label_frame_count(label: Dict) -> int:
    """The number of frames a video label covers, up to its last one."""
    indexes = frame_indexes(label.get("jsonResponse") or {})
    return indexes[-1] + 1 if indexes else 0


def with_annotation_types(json_response: Dict, json_interface: Optional[Dict]) -> Dict:
    """The json response, its annotations without a type typed after their job's shape tool when
    the job has a single one: labels imported without types are exported as the job draws them."""
    jobs = (json_interface or {}).get("jobs") or {}
    typed = dict(json_response)
    for job_id, job_response in json_response.items():
        tools = [
            tool for tool in (jobs.get(job_id) or {}).get("tools") or [] if tool in SHAPE_TOOLS
        ]
        annotations = (
            (job_response or {}).get("annotations") if isinstance(job_response, dict) else None
        )
        if len(tools) != 1 or not annotations:
            continue
        typed[job_id] = {
            **job_response,
            "annotations": [
                annotation if annotation.get("type") else {**annotation, "type": tools[0]}
                for annotation in annotations
            ],
        }
    return typed


class LabelFile(NamedTuple):
    """A file an export writes for a label of an asset, or for a frame of a video's label.

    `stem` names it, extension aside, the label's suffix included; `image` names the image it
    describes, extension aside, shared by every label of the asset; `frame` is the video frame's
    index; `json_response` is the label's or the frame's, its annotations typed.
    """

    stem: str
    image: str
    frame: Optional[int]
    json_response: Dict


def asset_label_files(
    asset: Dict,
    input_type: str,
    job_ids: Sequence[str],
    frame_count: int = 0,
    json_interface: Optional[Dict] = None,
) -> List[LabelFile]:
    """The files an export writes for an asset: one per label of an image; for a video, one per
    label and frame holding a shape of `job_ids`, frames with none left out.

    Several labels are told apart by their suffix, `<name>_label<n>`, all of the same image, which
    a YOLO export copies under each name; an image's suffix goes before its image extension,
    `two_label1.jpg`, so that its YOLO label file is `two_label1.txt`. A video's frames are named
    after `frame_count`, the video's number of frames, or the frames its labels cover when it is
    not known.
    """
    labels = labels_of(asset)
    external_id = safe_path(asset["externalId"])
    files = []
    if input_type != "VIDEO":
        extension = _image_extension(external_id)
        name = external_id.removesuffix(extension)
        for index, label in enumerate(labels, start=1):
            files.append(
                LabelFile(
                    f"{name}{label_suffix(index, len(labels))}{extension}",
                    external_id,
                    None,
                    with_annotation_types(label.get("jsonResponse") or {}, json_interface),
                )
            )
        return files

    count = frame_count or max((label_frame_count(label) for label in labels), default=0)
    for index, label in enumerate(labels, start=1):
        json_response = label.get("jsonResponse") or {}
        for frame in frame_indexes(json_response):
            response = json_response.get(str(frame), json_response.get(frame)) or {}  # type: ignore
            if not any((response.get(job_id) or {}).get("annotations") for job_id in job_ids):
                continue
            name = frame_name(external_id, frame, count)
            files.append(
                LabelFile(
                    f"{name}{label_suffix(index, len(labels))}",
                    name,
                    frame,
                    with_annotation_types(response, json_interface),
                )
            )
    return files


def video_metadata(frames_by_asset: Dict[str, List[str]]) -> str:
    """The content of the video metadata file: each video asset's frame names, by external id."""
    return json.dumps(frames_by_asset, sort_keys=True, indent=4)


def readme(
    project: Dict,
    label_format: str,
    export_type: str,
    date: Optional[datetime] = None,
    notes: Sequence[str] = (),
) -> str:
    """The content of the README file of an export, `notes` after its description."""
    return (
        "Exported Labels from KILI\n=========================\n\n"
        f"- Project name: {project['title']}\n"
        f"- Project identifier: {project['id']}\n"
        f"- Project description: {project.get('description') or ''}\n"
        f"- Export date: {(date or datetime.now()).strftime(r'%Y%m%d-%H%M%S')}\n"
        f"- Exported format: {label_format}\n"
        f"- Exported labels: {export_type}\n" + "".join(f"\n{note}\n" for note in notes)
    )


# Why an asset is left out of an export in pixel coordinates, and what the user can do: a PDF
# without its page sizes, an image or a video without its resolution
PAGE_SIZES_NOT_STORED = (
    "with their page sizes not stored in Kili",
    "Kili stores the page sizes of a PDF when it is first opened: open each of these assets once"
    " in Kili, then export again.",
)
RESOLUTION_NOT_STORED = (
    "with no stored resolution",
    "An asset's resolution is stored when it is first opened in Kili: open these assets, then"
    " export again.",
)


def size_not_stored(error: MissingAssetSizeError) -> Tuple[str, str]:
    """Why an asset whose conversion raised `error` is left out, and what the user can do."""
    if isinstance(error, MissingPageSizesError):
        return PAGE_SIZES_NOT_STORED
    return RESOLUTION_NOT_STORED


def left_out_note(external_ids: Sequence[str], reason: str, advice: str) -> List[str]:
    """The README's note on the assets an export left out for `reason`, each on a line of its
    own; none when no asset was left out."""
    if not external_ids:
        return []
    count = f"{len(external_ids)} asset{'s' if len(external_ids) > 1 else ''}"
    return [f"Left out, {reason} ({count}). {advice}\n" + "\n".join(f"- {e}" for e in external_ids)]


# An export of a project with ontology versions writes, in a folder of its own, the ontology of each
# version its labels were made with and a manifest of them
ONTOLOGIES_FOLDER = "ontologies"
ONTOLOGY_MANIFEST_FILE = f"{ONTOLOGIES_FOLDER}/manifest.json"
# The label field the API gives the version in, and the one an export in the Kili format writes
RECORDED_ONTOLOGY_VERSION_FIELD = "recordedOntologyVersion"
ONTOLOGY_VERSION_FIELD = "ontologyVersion"

# The labels an export writes: those of every ontology version, or of the project's current one
OntologyVersionFilter = Literal["all", "current"]


def ontology_file(number: int) -> str:
    """The file an export writes the ontology of version `number` to, from the archive's root."""
    return f"{ONTOLOGIES_FOLDER}/ontology_v{number}.json"


def label_ontology_version(label: Dict) -> Optional[int]:
    """The ontology version a label was made with, none for a label made before ontology
    versioning: read from the field the API gives it in, or from the one `write_ontology_versions`
    left it in. A label fetched without its version raises: it is not one made before
    versioning."""
    if RECORDED_ONTOLOGY_VERSION_FIELD in label:
        return label[RECORDED_ONTOLOGY_VERSION_FIELD]
    if ONTOLOGY_VERSION_FIELD in label:
        return label[ONTOLOGY_VERSION_FIELD]
    raise KeyError(f"A label was fetched without its `{RECORDED_ONTOLOGY_VERSION_FIELD}`")


def keep_labels_of_version(asset: Dict, number: int) -> bool:
    """Leaves out of the asset, in place, the labels made with another ontology version than
    `number`, those made before versioning included. Whether a label is left to export."""
    latest = asset.get("latestLabel")
    if latest is not None and label_ontology_version(latest) != number:
        asset["latestLabel"] = None
    for field in _LABEL_LISTS:
        if asset.get(field) is not None:
            asset[field] = [
                label
                for label in asset[field]
                if label is not None and label_ontology_version(label) == number
            ]
    return bool(labels_of(asset))


def write_ontology_versions(asset: Dict) -> None:
    """Names, in place, the ontology version of each label of the asset as an export in the Kili
    format writes it: `ontologyVersion`, null for a label made before versioning."""
    for label in labels_of(asset):
        if ONTOLOGY_VERSION_FIELD not in label:
            label[ONTOLOGY_VERSION_FIELD] = label.pop(RECORDED_ONTOLOGY_VERSION_FIELD, None)


class OntologyVersions:
    """The ontology versions of the labels an export writes: how many labels each was used for,
    and how many labels were made before ontology versioning."""

    def __init__(self) -> None:
        self.labels: Dict[int, int] = {}
        self.pre_versioning_labels = 0

    def add(self, asset: Dict) -> None:
        """Counts the labels of an asset the export writes."""
        for label in labels_of(asset):
            number = label_ontology_version(label)
            if number is None:
                self.pre_versioning_labels += 1
            else:
                self.labels[number] = self.labels.get(number, 0) + 1

    @property
    def numbers(self) -> List[int]:
        """The versions used, oldest first: those an export writes the ontology of."""
        return sorted(self.labels)


def ontology_snapshot(json_interface: Union[str, Dict]) -> str:
    """The content of a version's ontology file: its interface as saved, whether the API gave it
    as a string or parsed."""
    interface = json.loads(json_interface) if isinstance(json_interface, str) else json_interface
    return json.dumps(interface, indent=4)


def ontology_manifest(
    versions: OntologyVersions,
    current_version: int,
    version_filter: OntologyVersionFilter = "all",
) -> str:
    """The content of the manifest of an export's ontology versions: the project's current
    version, whether the export kept the labels of the current version only, each version its
    labels were made with, with its number of labels and its ontology file, and the number of
    labels made before versioning, which have no version."""
    return json.dumps(
        {
            "currentVersion": current_version,
            "ontologyVersionFilter": version_filter,
            "versions": [
                {
                    "version": number,
                    "labels": versions.labels[number],
                    "ontology": ontology_file(number),
                }
                for number in versions.numbers
            ],
            "preVersioningLabels": versions.pre_versioning_labels,
        },
        indent=4,
    )


def ontology_files(
    versions: OntologyVersions,
    snapshots: Dict[int, Union[str, Dict]],
    current_version: int,
    version_filter: OntologyVersionFilter = "all",
) -> Dict[str, str]:
    """Every file of an export's ontology versions, by its path from the archive's root: the
    ontology of each version its labels were made with, from the interfaces fetched by version
    number (`snapshots`), and their manifest. A version without its interface raises."""
    missing = [number for number in versions.numbers if number not in snapshots]
    if missing:
        raise ValueError(f"No ontology found for the versions {missing}")
    files = {
        ontology_file(number): ontology_snapshot(snapshots[number]) for number in versions.numbers
    }
    files[ONTOLOGY_MANIFEST_FILE] = ontology_manifest(versions, current_version, version_filter)
    return files


class YoloFolder(NamedTuple):
    """A folder of a YOLO export: its task, its classes, whether it writes the bounding boxes as
    polygons, whether its classes are named after their job too, and where the images are from it.
    """

    task: YoloTask
    categories: Dict[str, JobCategory]
    boxes_as_polygons: bool = False
    with_job: bool = True
    images: str = "images"


def _box_task(label_format: LayoutFormat, bounding_boxes: YoloBoundingBoxes) -> YoloTask:
    """The task the bounding boxes are written for. YOLO v4 has no other task than detect."""
    return "detect" if label_format == "yolo_v4" else _BOX_TASKS[bounding_boxes]


def yolo_tasks(
    json_interface: Optional[Dict],
    label_format: LayoutFormat,
    bounding_boxes: YoloBoundingBoxes = "box",
) -> List[YoloTask]:
    """The tasks a YOLO export writes a dataset for: the bounding boxes' task with a bounding box
    job, then segment with a polygon or semantic job. YOLO v4 has detect only."""
    tasks: List[YoloTask] = []
    if jobs_with_tools(json_interface, BOX_TOOLS):
        tasks.append(_box_task(label_format, bounding_boxes))
    if (
        label_format != "yolo_v4"
        and jobs_with_tools(json_interface, SEGMENT_TOOLS)
        and "segment" not in tasks
    ):
        tasks.append("segment")
    return tasks


def _job_categories(job_id: str, job: Job, first_id: int = 0) -> Dict[str, JobCategory]:
    return {
        get_category_full_name(job_id, category): JobCategory(
            category_name=category, id=first_id + index, job_id=job_id
        )
        for index, category in enumerate((job.get("content") or {}).get("categories") or {})
    }


def yolo_folders(
    json_interface: Optional[Dict],
    label_format: LayoutFormat,
    split: bool,
    bounding_boxes: YoloBoundingBoxes = "box",
) -> Dict[str, YoloFolder]:
    """The folders a YOLO export writes, by path in the archive.

    Split, a folder per job, written for the job's own task: segment with a polygon or semantic
    tool, its bounding boxes as polygons; the bounding boxes' task otherwise. Merged, a folder per
    task, at the archive's root when there is one: its jobs' classes numbered one after the other.
    """
    jobs = exported_jobs(json_interface, label_format)
    if split:
        folders = {}
        for job_id, job in jobs.items():
            is_segment = label_format != "yolo_v4" and bool(
                jobs_with_tools({"jobs": {job_id: job}}, SEGMENT_TOOLS)
            )
            task = "segment" if is_segment else _box_task(label_format, bounding_boxes)
            # A job's folder is the only place for its bounding boxes
            folders[job_id] = YoloFolder(
                task,
                _job_categories(job_id, job),
                boxes_as_polygons=task == "segment",
                with_job=False,
                images="../images",
            )
        return folders

    tasks = yolo_tasks(json_interface, label_format, bounding_boxes)
    folders = {}
    for task in tasks:
        boxes_as_polygons = task == "segment" and bounding_boxes == "polygon"
        if task != "segment":
            tools = BOX_TOOLS
        else:
            tools = SHAPE_TOOLS if boxes_as_polygons else SEGMENT_TOOLS
        categories: Dict[str, JobCategory] = {}
        for job_id, job in jobs_with_tools({"jobs": jobs}, tools).items():
            categories.update(_job_categories(job_id, job, first_id=len(categories)))
        path = task if len(tasks) > 1 else ""
        folders[path] = YoloFolder(
            task, categories, boxes_as_polygons, images="../images" if path else "images"
        )
    return folders


def yolo_readme_notes(folders: Dict[str, YoloFolder], several_labels: bool = False) -> List[str]:
    """What the README says of a YOLO export whose datasets have folders of their own, or that
    holds an asset with several labels."""
    notes = []
    if any(folders):
        notes.append(
            "Each dataset's folder holds its data.yaml and labels/; the images are shared, in "
            "images/ at the archive's root. YOLO reads a dataset's labels next to its images: to "
            "train on one, put its labels/ beside images/ (or images/ inside its folder)."
        )
    if several_labels:
        notes.append(
            "When the archive holds the images, an asset with several labels has one copy of its "
            "image, or of a video's frame, per label, named after the label's file: "
            "images/<name>_label<n>.<extension> beside labels/<name>_label<n>.txt. An image's copy "
            "for a label with no shape is a background image."
        )
    return notes


def yolo_class_file(folder: YoloFolder, label_format: LayoutFormat) -> Tuple[str, str]:
    """The name and content of a YOLO folder's class file: classes.txt for YOLO v4; data.yaml
    otherwise, its images for training and validation, its classes named after their job too when
    the folder merges several, each a quoted string, so that a name like NO stays one."""
    names = [
        f"{category.job_id}/{category.category_name}" if folder.with_job else category.category_name
        for category in folder.categories.values()
    ]
    if label_format == "yolo_v4":
        return "classes.txt", "".join(
            f"{category.id} {name}\n" for category, name in zip(folder.categories.values(), names)
        )
    images = f"train: {folder.images}\nval: {folder.images}\n"
    if label_format == "yolo_v5":
        return "data.yaml", images + "names:\n" + "".join(
            f"  {index}: {json.dumps(name)}\n" for index, name in enumerate(names)
        )
    if label_format in ("yolo", "yolo_v7", "yolo_v8"):
        quoted = ", ".join(json.dumps(name) for name in names)
        return "data.yaml", f"{images}nc: {len(names)}\nnames: [{quoted}]\n"
    raise ValueError(f"Unknown YOLO format: {label_format}")


def yolo_label_filename(name: str) -> str:
    """The YOLO label file of an image or a frame: its name, image extension aside, in .txt, as
    YOLO looks for it."""
    return f"{PurePosixPath(name).with_suffix('') if _image_extension(name) else name}.txt"


def yolo_label_file(json_response: Dict, folder: YoloFolder) -> str:
    """The content of a YOLO label file, for a label's json response or a frame's: a line per
    shape of the folder's jobs, written for its task.

    An export writes it even empty: the image is then a background one for the folder's task.
    """
    job_ids = list(dict.fromkeys(category.job_id for category in folder.categories.values()))
    label = {"jsonResponse": json_response}
    return "".join(
        " ".join(str(value) for value in line) + "\n"
        for job_id in job_ids
        for line in convert_from_kili_to_yolo_format(
            job_id, label, folder.categories, folder.task, folder.boxes_as_polygons
        )
    )
