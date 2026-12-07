"""The categories of a job across the ontology versions an export holds."""

from typing import Dict, List, Mapping, Sequence

from kili_formats.types import Job


def removed_categories(job_id: str, job: Job, older_jobs: Sequence[Mapping[str, Job]]) -> List[str]:
    """The categories the job held in older ontology versions and no longer holds.

    Args:
        job_id: The job, as the ontologies name it.
        job: The job in the current ontology.
        older_jobs: The jobs of each older ontology version, the newest version first.

    Returns:
        The removed categories, those of the newest version first, each once.
    """
    current = (job.get("content") or {}).get("categories") or {}
    removed: Dict[str, None] = {}
    for jobs in older_jobs:
        older = ((jobs.get(job_id) or {}).get("content") or {}).get("categories") or {}
        removed.update(dict.fromkeys(category for category in older if category not in current))
    return list(removed)
