"""Serialize managed pilot updates that span shared CSV files."""
from contextlib import contextmanager
import fcntl
from functools import wraps
import os
from pathlib import Path


@contextmanager
def exclusive_lock(path):
    with Path(path).open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def serialize_updates(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        lock_path = os.environ.get("PIPELINE_CSV_LOCK")
        if lock_path:
            with exclusive_lock(lock_path):
                return function(*args, **kwargs)
        return function(*args, **kwargs)
    return wrapped

def managed_review(task_id, review_id, expected_status):
    """Verify worker ownership before writing a review decision."""
    worker = os.environ.get("PIPELINE_WORKER_ID")
    if not worker:
        return None
    from task_manager.task_manager import TaskManager

    manager = TaskManager(Path(os.environ["PIPELINE_STATE_FILE"]), task_timeout_hours=None)
    task = manager.get_task(review_id) if review_id else None
    if not task or task["type"] != "review_dp" or task["parent_id"] != task_id:
        raise ValueError("Use the claimed review task ID for this draft")
    if task["status"] != expected_status.value and task["locked_by"] != worker:
        raise ValueError("Review is not owned by this worker")
    return manager, worker, task["status"] == expected_status.value


def finish_managed_review(review, review_id, status, artifact):
    manager, worker, finished = review
    if not finished and not manager.complete_task(
            review_id, worker, status, {"decision_path": str(artifact)}):
        raise ValueError("Could not record review decision in the queue")
