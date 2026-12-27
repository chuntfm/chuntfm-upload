"""Signed decisions of the station, and withdrawals of the hosts."""

import logging
import re

from publisher import deletions, files, records, shows, signing
from publisher.files import Rejected
from publisher.run import Run

log = logging.getLogger("cron")
OLDEST, NEWEST = 86_400, 300  # seconds before and after now


# Decisions

def read_all(run: Run) -> None:
    """Checks new decisions. Valid ones are noted in the state folder at once."""
    numbers = [number for number in run.numbers("decisions") if not run.store.noted(number)]
    if not numbers:
        return
    try:
        with files.open_file(run.settings.approval_secret_file) as file:
            text = file.read(1000).decode("ascii", "replace").strip()
    except (FileNotFoundError, Rejected):
        text = ""
    if not re.fullmatch(r"[0-9a-f]{64}", text):
        run.alert("approval-secret", "There is a decision of the station, but no approval secret. Run set_password.py.")
        return
    run.solved("approval-secret")
    for number in numbers:
        run.guard(f"decision-{number}", _read_one, run, number, bytes.fromhex(text))


def _read_one(run: Run, number: int, secret: bytes) -> None:
    path = run.folder / "decisions" / f"{number}.json"
    request = run.request(number)
    if request is None or request["kind"] == "withdrawal":
        files.remove(path)
        return
    try:
        run.store.note(_checked(run, request, path, secret))
        log.info("Request %s: a valid decision was noted", number)
    except Rejected as problem:
        run.alert(f"decision-{number}", f"The decision on request {number} was not accepted: {problem}. The request is open again.")
        files.remove(path)
    except FileNotFoundError:
        pass


def _checked(run: Run, request: dict, path, secret: bytes) -> dict:
    """Returns the note of a valid decision. The signed text is built from own data, except for number, kind and places."""
    number = request["number"]
    decision = records.read_decision(files.read_json(path))
    if decision["number"] != number:
        raise Rejected("the number does not fit")
    if request["kind"] == "deletion":
        job = run.store.load(run.store.done, request["upload"])
        if not job or not request["places"] or not set(request["places"]) <= set(job["record"]["places"]):
            raise Rejected("this system has no published show for it")
        name, key, places, length = job["record"]["name"], job["record"]["mixcloud_key"], request["places"], None
    else:
        job = run.store.load(run.store.work, request["upload"])
        if not job or job["step"] != "approval":
            raise Rejected("no show waits for it")
        name, key, places, length = job["record"]["name"], None, None, job["record"]["length"]
    text = signing.canonical(number, request["kind"], name, key, places, length, decision["decision"], decision["time"])
    if not signing.is_valid(secret, text, decision["signature"]):
        raise Rejected("the signature is wrong")
    now = int(run.now().timestamp())
    if not now - OLDEST <= decision["time"] <= now + NEWEST:
        raise Rejected("the signature is too old or from the future")
    if run.store.was_used(decision["signature"], number):
        raise Rejected("this request was already decided")
    return {
        "number": number, "kind": request["kind"], "upload": request["upload"], "decision": decision["decision"],
        "reason": records.clean_reason(decision["reason"]), "mixcloud_key": key, "places": places,
        "signature": decision["signature"],
    }


def carry_out(run: Run) -> list[str]:
    """Approved shows first, then deletions, then refusals. Returns the IDs of the shows that were approved."""
    approved = []
    noted = run.store.all_noted()
    for item in noted:
        if not run.store.was_used(item["signature"], item["number"]):
            run.store.remember_signature(item["signature"], item["number"], run.now())
    groups = [("show", "approve"), ("deletion", "approve"), ("deletion", "refuse"), ("show", "refuse")]
    for group in groups:
        for item in noted:
            if (item["kind"], item["decision"]) == group:
                action = {
                    ("show", "approve"): _approve_show, ("deletion", "approve"): deletions.carry_out,
                    ("deletion", "refuse"): deletions.refuse, ("show", "refuse"): _refuse_show,
                }[group]
                run.guard(f"request-{item['number']}", action, run, item)
                if group == groups[0]:
                    approved.append(item["upload"])
    return approved


def _approve_show(run: Run, noted: dict) -> None:
    job = run.store.load(run.store.work, noted["upload"])
    if job and job["step"] in ("approval", "measured"):
        shows.approve(run, job)
    run.finish_request(noted["number"])


def _refuse_show(run: Run, noted: dict) -> None:
    job = run.store.load(run.store.work, noted["upload"])
    if job and job["step"] in ("approval", "failing"):
        shows.refuse(run, job, noted["reason"])
    run.finish_request(noted["number"])


# Withdrawals

def handle_requests(run: Run) -> None:
    """Carries out withdrawals and removes requests that nobody can decide any more."""
    for request in run.requests():
        if not run.store.noted(request["number"]):
            action = {"withdrawal": _withdraw, "deletion": _tidy_deletion, "show": _tidy_show}[request["kind"]]
            run.guard(f"request-{request['number']}", action, run, request)


def _is_moving(run: Run, upload: str) -> bool:
    """Whether the upload is still in incoming/ or in queue/."""
    return any(files.is_folder(run.folder / name / upload) for name in ("incoming", "queue"))


def _withdraw(run: Run, request: dict) -> None:
    """Never deletes anything on Mixcloud or in the archive."""
    upload, store = request["upload"], run.store
    log.info("Request %s: withdrawal of %s", request["number"], upload)
    if (job := store.load(store.work, upload)) and job["step"] != "archiving":
        if job.get("type") == "edit":
            run.finish_request(request["number"])
            return
        if job["step"] in shows.NOT_SENT and job.get("record"):
            job["step"] = "withdrawing"
            store.save(store.work, job)
            shows.advance(run, job)
        return  # otherwise it has to be clear first whether the show is on Mixcloud
    if job := store.load(store.done, upload):
        if job["record"]["state"] == "published":
            run.change(job["record"], "published", notice="withdrawn_too_late", attention=job["record"]["attention"])
            store.save(store.done, job)
            run.write_status(job["record"])
        run.finish_request(request["number"])
        return
    if files.is_folder(run.folder / "incoming" / upload):
        return
    record = run.read_status(upload)
    if files.is_folder(run.folder / "queue" / upload):
        if shows.is_correction(run, upload):
            run.finish_request(request["number"])
            return
        files.remove_folder(run.folder / "queue" / upload)
        state = "withdrawn"
    else:
        state = "deleted" if store.load(store.failed, upload) or (record and record["state"] == "failed") else "withdrawn"
    job = store.load(store.failed, upload)
    record = (job or {}).get("record") or record
    if job:
        files.remove_folder(store.failed / upload)
    if record and record["type"] == "upload" and record["state"] in ("approval", "waiting", "processing", "failed"):
        run.change(record, state, places=[])
        run.write_status(record)
    shows.finish_withdrawal(run, upload)
    store.remove(store.failed, upload)


def _tidy_deletion(run: Run, request: dict) -> None:
    job = run.store.load(run.store.done, request["upload"])
    if not job:
        run.alert(f"request-{request['number']}", "A deletion was requested for a show that this system has not published. The request was removed.")
    if not job or not job["record"]["places"]:
        run.finish_request(request["number"])


def _tidy_show(run: Run, request: dict) -> None:
    """A failed show keeps its request, since the station can move it back to queue/."""
    upload, store = request["upload"], run.store
    if _is_moving(run, upload) or files.is_folder(store.failed / upload):
        return
    job = store.load(store.work, upload)
    if not job or job["step"] not in shows.NOT_SENT or job.get("approved"):
        run.finish_request(request["number"])
