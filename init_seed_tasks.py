"""Import Terminal-Bench legacy and Harbor (2.x) tasks as seed_dp records."""
import argparse
from pathlib import Path
import tomllib

from task_manager.task_manager import TaskManager

ROOT = Path(__file__).resolve().parent
DEFAULT_STATE = ROOT / "state" / "generation_state.json"


def read_text(path):
    return path.read_text(encoding="utf-8")


def task_format(task_dir):
    if (task_dir / "instruction.md").is_file() and (task_dir / "task.toml").is_file():
        return "harbor"
    if (task_dir / "task.yaml").is_file():
        return "legacy"
    return None


def extract_task_data(task_dir):
    """Read instructions, environment recipe, and verifier text, without solutions.

    Preserve original content (including benchmark notices). Binary fixtures stay
    in the source checkout; environment_files lists their relative locations.
    """
    task_dir = Path(task_dir).resolve()
    fmt = task_format(task_dir)
    if fmt is None:
        raise ValueError(f"Not a supported task directory: {task_dir}")

    if fmt == "harbor":
        instruction = read_text(task_dir / "instruction.md")
        task_toml = read_text(task_dir / "task.toml")
        config = tomllib.loads(task_toml)
        # Compatibility field for existing idea agents. Original TOML and
        # instruction are also available separately, without conversion.
        task_yaml = "instruction: |\n" + "\n".join(
            "  " + line for line in instruction.splitlines()
        ) + "\n"
        context_dir = task_dir / "environment"
        docker_path = context_dir / "Dockerfile"
        image = config.get("environment", {}).get("docker_image")
    else:
        instruction = None
        task_toml = None
        task_yaml = read_text(task_dir / "task.yaml")
        context_dir = task_dir
        docker_path = task_dir / "Dockerfile"
        image = None

    if not docker_path.is_file() and not image:
        raise ValueError(f"No Dockerfile or configured Docker image: {task_dir}")
    tests_dir = task_dir / "tests"
    tests = {
        path.relative_to(tests_dir).as_posix(): read_text(path)
        for path in sorted(tests_dir.rglob("*"))
        if path.is_file() and path.suffix in {".py", ".sh"}
    }
    if not tests:
        raise ValueError(f"No Python or shell verifier files: {task_dir}")
    environment_files = (
        [path.relative_to(context_dir).as_posix()
         for path in sorted(context_dir.rglob("*")) if path.is_file()]
        if fmt == "harbor" else []
    )
    return {
        "task_name": task_dir.name,
        "task_format": fmt,
        "instruction": instruction,
        "task_yaml": task_yaml,
        "task_toml": task_toml,
        "dockerfile": read_text(docker_path) if docker_path.is_file() else None,
        "docker_image": image,
        "test_files": tests,
        "environment_files": environment_files,
        "source_path": str(task_dir),
        "environment_path": str(context_dir),
        "evaluation_only": True,
    }


def import_seed_tasks(tasks_directory, state_file=DEFAULT_STATE, selected_task=None):
    root = Path(tasks_directory).resolve()
    if not root.is_dir():
        raise ValueError(f"Tasks directory not found: {root}")
    candidates = [root] if task_format(root) else sorted(
        path for path in root.iterdir() if path.is_dir() and task_format(path)
    )
    if selected_task:
        candidates = [path for path in candidates if path.name == selected_task]
    if not candidates:
        raise ValueError(f"No supported seed tasks found in {root}"
                         + (f" matching {selected_task}" if selected_task else ""))

    # Validate every selected task before writing to state.
    records = [extract_task_data(path) for path in candidates]
    tm = TaskManager(Path(state_file))
    existing = {
        (task["data"].get("task_name"), task["data"].get("task_format", "legacy"))
        for task in tm._load_state()["tasks"].values() if task["type"] == "seed_dp"
    }
    created = []
    skipped = []
    tm.update_workflow_metadata({
        "workflow_type": "dp_generation",
        "initialization_method": "eval_tasks_directory",
    })
    for record in records:
        key = (record["task_name"], record["task_format"])
        if key in existing:
            skipped.append(record["task_name"])
            continue
        task_id = tm.create_task(task_type="seed_dp", data=record)
        created.append((task_id, record["task_name"]))
        existing.add(key)
    return created, skipped, tm.get_status_summary()


def main():
    import os
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tasks_directory", type=Path, help="One task or directory of tasks")
    parser.add_argument("--task", help="Import only this task name")
    parser.add_argument("--state-file", type=Path,
                        default=Path(os.environ.get("PIPELINE_STATE_FILE", DEFAULT_STATE)))
    args = parser.parse_args()
    try:
        created, skipped, summary = import_seed_tasks(
            args.tasks_directory, args.state_file, args.task
        )
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Import failed: {exc}\n")
    for task_id, name in created:
        print(f"Created task {task_id} for {name}")
    for name in skipped:
        print(f"Skipped already imported task: {name}")
    print(f"Created {len(created)} seed_dp task(s); skipped {len(skipped)}.")
    print(f"Total tasks: {summary['total_tasks']}")
    print(f"By status: {summary['status_counts']}")
    print(f"By type: {summary['type_counts']}")


if __name__ == "__main__":
    main()
