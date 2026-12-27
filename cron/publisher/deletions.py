"""The delete path: removes a show from Mixcloud after a valid signed approval. Nothing else may delete a show."""

import logging

from publisher.mixcloud import Gone, NotConnected, RateLimited, Refused, Unavailable, Unclear
from publisher.records import text_of
from publisher.run import Run

log = logging.getLogger("cron")
GONE = "The show was already gone on Mixcloud."


def carry_out(run: Run, noted: dict) -> None:
    """noted: an own note of an approval. The show is found by the key that was stored when it was published."""
    job = run.store.load(run.store.done, noted["upload"])
    record = job["record"]
    if "mixcloud" not in record["places"]:  # it was removed, but the run was interrupted
        return _finish(run, noted, job)
    key = record["mixcloud_key"]
    if key != noted["mixcloud_key"]:
        return _failed(run, noted, job, "The show has changed since the approval.")
    if not noted.get("sent"):
        if run.store.has_successor(job):
            return _removed(run, noted, job, was_gone=True)
        until = run.store.limited_until()
        if until and run.now() < until:
            return None
        if not run.store.count_deletion(noted["number"], run.now(), run.settings.max_deletions_per_day):
            log.info("Request %s waits: the limit of deletions is reached today", noted["number"])
            return None

        def before() -> None:
            noted["sent"] = text_of(run.now())
            run.store.note(noted)

        try:
            run.mixcloud.delete_show(key, before)
            return _removed(run, noted, job)
        except NotConnected as problem:
            log.warning("Request %s has to wait: %s", noted["number"], problem)
            return None
        except RateLimited as limit:
            run.store.limit(limit.until)
            noted["sent"] = None
            run.store.note(noted)
            return None
        except Refused as problem:
            return _failed(run, noted, job, f"Mixcloud did not accept the deletion: {problem}")
        except Gone:
            noted["was_gone"] = True
        except Unclear as problem:
            log.warning("Request %s: the outcome is not clear: %s", noted["number"], problem)
    # The delete request is not repeated, since another show could have the same address by now
    try:
        is_there = run.mixcloud.show(key) is not None
    except RateLimited as limit:
        return run.store.limit(limit.until)
    except Unavailable as problem:
        log.warning("Request %s has to wait: %s", noted["number"], problem)
        return None
    if is_there:
        return _failed(run, noted, job, "Mixcloud did not confirm the deletion, and the show is still there. Please ask for it again.")
    return _removed(run, noted, job, was_gone=noted.get("was_gone", False))


def _removed(run: Run, noted: dict, job: dict, was_gone: bool = False) -> None:
    left = [place for place in job["record"]["places"] if place != "mixcloud"]
    notes = {"notice": "gone", "reason": GONE} if was_gone else {}
    run.change(job["record"], "published" if left else "deleted", places=left, **notes)
    log.info("Request %s: %s was deleted on Mixcloud", noted["number"], job["record"]["mixcloud_key"])
    _finish(run, noted, job)


def _failed(run: Run, noted: dict, job: dict, reason: str) -> None:
    run.change(job["record"], "published", notice="deletion_failed", reason=reason)
    run.alert(f"deletion-{noted['number']}", f"\"{job['record']['name']}\" was not deleted.\n{reason}\nRequest: {noted['number']}")
    _finish(run, noted, job)


def refuse(run: Run, noted: dict) -> None:
    """The station did not approve the deletion."""
    job = run.store.load(run.store.done, noted["upload"])
    if "mixcloud" in job["record"]["places"]:
        run.change(job["record"], "published", notice="deletion_refused", reason=noted["reason"])
    _finish(run, noted, job)


def _finish(run: Run, noted: dict, job: dict) -> None:
    run.store.save(run.store.done, job)
    run.write_status(job["record"])
    run.finish_request(noted["number"])
