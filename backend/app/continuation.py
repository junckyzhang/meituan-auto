"""Best-effort continuation must never undo a committed browser receipt."""
import logging


def resume_browser_work(operations,actor,host_id,command_id=None):
    try:
        operations.resume_host(actor,host_id,command_id)
    except Exception as exc:
        # Keep receipt delivery independent; the next authenticated claim and
        # scheduler tick retry from the persisted cycle/command state.
        logging.warning('Browser continuation deferred (%s)',type(exc).__name__)
