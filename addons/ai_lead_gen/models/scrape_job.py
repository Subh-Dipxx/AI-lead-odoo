# -*- coding: utf-8 -*-
import logging
import sys
import threading

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Process-local registry of scrape worker threads. Cron and action_start share
# this so a watchdog tick cannot launch a second worker for a live job.
_WORKER_THREADS = {}
_WORKER_THREADS_LOCK = threading.Lock()


def _worker_thread_alive(job_id):
    with _WORKER_THREADS_LOCK:
        t = _WORKER_THREADS.get(job_id)
        if t is not None and t.is_alive():
            return True
    name = "ai_scrape_job_%s" % job_id
    return any(th.name == name and th.is_alive() for th in threading.enumerate())


class AiScrapeJob(models.Model):
    """A background scraping run. Odoo cron picks up 'queued'/'running' jobs
    and advances them a page at a time via ai.scrape.service, so a run killed
    mid-way resumes from `cursor_page` instead of restarting (requirement:
    resumable pagination cursor).
    """
    _name = "ai.scrape.job"
    _description = "AI Lead Scrape Job"
    _order = "create_date desc"
    _inherit = ["mail.thread"]

    name = fields.Char(default="New Scrape Job", required=True)
    target_profile = fields.Text(
        required=True,
        help="Free-text target profile, e.g. 'SaaS companies in Berlin hiring developers'.",
    )
    state = fields.Selection(
        [("draft", "Draft"), ("queued", "Queued"), ("running", "Running"),
         ("paused", "Paused"), ("done", "Done"), ("error", "Error"),
         ("cancelled", "Cancelled")],
        default="draft", tracking=True,
    )
    source_url = fields.Char(help="Root source URL/domain being scraped.")
    source_type = fields.Selection(
        [("url", "Configured URL"), ("discovery", "Web Discovery (BeautifulSoup)")],
        default="discovery", required=True,
    )
    cursor_page = fields.Integer(default=0, help="Resumable pagination cursor.")
    total_pages_hint = fields.Integer(default=0)
    discovered_urls = fields.Json(
        default=list,
        help="URLs discovered for this scrape job.",
    )
    leads_created = fields.Integer(default=0, readonly=True)
    leads_deduped = fields.Integer(default=0, readonly=True,
                                    help="Candidates skipped because they matched an existing lead.")
    target_valid_leads = fields.Integer(default=40, help="Target count of verified CRM leads (default: 40).")
    max_search_pages = fields.Integer(default=12, help="Maximum number of search pages to iterate.")
    location_filter = fields.Char(string="Optional Location", help="e.g. London, Germany, San Francisco")
    industry_filter = fields.Char(string="Optional Industry / Intent", help="e.g. AI / SaaS / Hiring Developers")

    search_page = fields.Integer(default=1, help="Current progressive search page index.")
    search_query_index = fields.Integer(default=0, help="Current search query variation index.")
    urls_processed = fields.Integer(default=0, readonly=True, help="Total search result URLs processed.")
    companies_visited = fields.Integer(default=0, readonly=True, help="Total company websites visited.")
    companies_extracted = fields.Integer(default=0, readonly=True, help="Total candidate companies extracted.")
    leads_rejected = fields.Integer(default=0, readonly=True, help="Total candidate entries rejected.")
    leads_imported = fields.Integer(default=0, readonly=True, help="Total candidates imported into CRM.")
    current_processing_url = fields.Char(string="Currently Processing URL", readonly=True)

    candidate_ids = fields.One2many("ai.scrape.candidate", "job_id", string="Extracted Candidates")
    cancel_requested = fields.Boolean(default=False)
    error_message = fields.Text()
    log_ids = fields.One2many("ai.scrape.job.log", "job_id", string="Progress Log")
    progress_percent = fields.Float(compute="_compute_progress", store=False)

    @api.depends("leads_created", "target_valid_leads")
    def _compute_progress(self):
        for job in self:
            target = job.target_valid_leads or 40
            job.progress_percent = min(100.0, round(100.0 * job.leads_created / target, 1))

    def action_import_selected_candidates(self):
        self.ensure_one()
        selected_cand = self.candidate_ids.filtered(lambda c: c.selected and c.state in ("candidate", "duplicate"))
        if not selected_cand:
            raise UserError("Please select at least one valid candidate row to import.")
        selected_cand.action_import_to_crm()

    def action_import_all_valid_candidates(self):
        self.ensure_one()
        if self.state in ("queued", "running"):
            raise UserError("Scraping is still in progress. Please wait until the job finishes before importing leads.")
        valid_cand = self.candidate_ids.filtered(lambda c: c.state == "candidate")
        if not valid_cand:
            raise UserError("No valid unimported candidates found in this job.")
        valid_cand.action_import_to_crm()

    def _safe_write(self, values):
        """Write ORM fields without manually managing the active DB cursor.

        Performs the write on the active env if possible; if the underlying
        cursor/connection is closed or the write fails due to a DB error, open
        a fresh short-lived registry.cursor() and perform the write there. This
        prevents background workers from holding on to stale/closed cursors.
        """
        try:
            return self.write(values)
        except Exception:
            _logger.exception("Failed to update scrape job %s with values=%s on current cursor; retrying with fresh cursor", self.id, values)
        try:
            # Attempt to perform write with a fresh cursor/Environment
            import odoo
            registry = odoo.registry(self.env.cr.dbname)
            with registry.cursor() as cr:
                env = api.Environment(cr, odoo.SUPERUSER_ID, {})
                job = env['ai.scrape.job'].browse(self.id)
                job.write(values)
                cr.commit()
            return True
        except Exception:
            _logger.exception("Retry write failed for scrape job %s with values=%s", self.id, values)
            return False
 
    def _log(self, message):
        """Persist log entries without forcing commit on the live Odoo cursor.

        If the current cursor is invalid, open a fresh cursor to persist the
        log message so background network IO does not prevent logging.
        """
        try:
            self.env["ai.scrape.job.log"].create({"job_id": self.id, "message": message})
        except Exception:
            _logger.exception("Failed to write scrape log for job %s: %s on current cursor; retrying with fresh cursor", self.id, message)
            try:
                import odoo
                registry = odoo.registry(self.env.cr.dbname)
                with registry.cursor() as cr:
                    env = api.Environment(cr, odoo.SUPERUSER_ID, {})
                    env["ai.scrape.job.log"].create({"job_id": self.id, "message": message})
                    cr.commit()
            except Exception:
                _logger.exception("Failed to write scrape log for job %s after retry: %s", self.id, message)
                return
        _logger.info("[scrape job %s] %s", self.id, message)

    @api.model
    def _run_job_async(self, db_name, job_id):
        """Background worker method executed in a separate thread with an isolated DB cursor.

        This implementation avoids relying on a single long-lived DB cursor by
        using short-lived registry.cursor() scopes for each group of ORM reads/writes
        and by retrying transient DB connection errors. The current scraping
        logic (discover_and_scrape) is invoked inside a fresh cursor; if the
        cursor/connection is lost during the long-running operation, the worker
        will retry a bounded number of times and persist an error if retries
        are exhausted.
        """
        import odoo
        import time
        try:
            import psycopg2
            InterfaceError = psycopg2.InterfaceError
        except Exception:
            InterfaceError = Exception

        registry = odoo.registry(db_name)

        # Initial short transaction: mark job running and log start.
        try:
            with registry.cursor() as cr:
                env = api.Environment(cr, odoo.SUPERUSER_ID, {})
                job = env["ai.scrape.job"].browse(job_id)
                if not job.exists() or job.cancel_requested:
                    return
                _logger.info("Background thread started for scrape job %s", job_id)
                job._safe_write({"state": "running"})
                job._log("[SCRAPE] Background scraping started...")
                cr.commit()
        except Exception as exc:
            _logger.exception("Failed to initialize background scrape job %s: %s", job_id, exc)
            return

        # Import the off-env scraper helper once (it performs network work
        # outside of Odoo cursor contexts and persists via short-lived cursors).
        try:
            from ..services.scrape_service_impl import discover_and_scrape_off_env
        except Exception:
            discover_and_scrape_off_env = None

        # Main execution with bounded retries on DB InterfaceError.
        max_retries = 3
        attempt = 0
        while True:
            attempt += 1
            try:
                # Quick check in a short transaction whether the job still exists
                # and is not cancelled.
                with registry.cursor() as cr:
                    env = api.Environment(cr, odoo.SUPERUSER_ID, {})
                    job = env["ai.scrape.job"].browse(job_id)
                    if not job.exists() or job.cancel_requested:
                        if job and job.cancel_requested:
                            try:
                                job._safe_write({"state": "cancelled"})
                                job._log("Job cancelled by user.")
                            except Exception:
                                _logger.exception("Failed to mark job %s cancelled", job_id)
                        return
                    cr.commit()

                # Run the network-heavy scraping outside of any DB cursor.
                if discover_and_scrape_off_env is None:
                    raise RuntimeError("Off-environment scraper helper not found")
                finished = discover_and_scrape_off_env(db_name, job_id)

                # After network work finished, reopen a short cursor to persist final job state.
                with registry.cursor() as cr2:
                    env2 = api.Environment(cr2, odoo.SUPERUSER_ID, {})
                    job2 = env2["ai.scrape.job"].browse(job_id)
                    if not job2.exists():
                        cr2.commit()
                        break

                    if job2.cancel_requested:
                        job2._safe_write({"state": "cancelled"})
                        job2._log("Job cancelled by user.")
                    elif job2.state == "error":
                        job2._log("Job ended with errors.")
                    elif finished or job2.leads_created > 0:
                        job2._safe_write({"state": "done"})
                        job2._log(f"Job completed with {job2.leads_created} created leads.")
                    else:
                        job2._safe_write({"state": "done"})
                        job2._log("Job finished batch.")
                    cr2.commit()
                break

            except InterfaceError as exc:  # psycopg2.InterfaceError / connection issues
                _logger.exception("Transient DB InterfaceError in background scrape job %s (attempt %s): %s", job_id, attempt, exc)
                if attempt >= max_retries:
                    # Persist error status using a fresh cursor.
                    try:
                        with registry.cursor() as err_cr:
                            err_env = api.Environment(err_cr, odoo.SUPERUSER_ID, {})
                            err_job = err_env["ai.scrape.job"].browse(job_id)
                            err_job._safe_write({
                                "state": "error",
                                "error_message": str(exc),
                            })
                            err_job._log(f"[SCRAPE] ERROR: {exc}")
                            err_cr.commit()
                    except Exception:
                        _logger.exception("Failed to persist error state for job %s after InterfaceError", job_id)
                    break
                # Backoff then retry with a fresh cursor.
                time.sleep(5 * attempt)
                continue

            except Exception as exc:
                # Non-interface errors: attempt to roll back and persist error.
                _logger.exception("Error in background scrape job %s", job_id)
                try:
                    with registry.cursor() as err_cr:
                        err_env = api.Environment(err_cr, odoo.SUPERUSER_ID, {})
                        err_job = err_env["ai.scrape.job"].browse(job_id)
                        err_job._safe_write({
                            "state": "error",
                            "error_message": str(exc),
                        })
                        err_job._log(f"[SCRAPE] ERROR: {exc}")
                        err_cr.commit()
                except Exception:
                    _logger.exception("Failed to persist error state for job %s", job_id)
                break

    def _register_hook(self):
        """On process start, no previous daemon worker can still be alive.

        Requeue queued/running rows so the cron watchdog can spawn a new
        worker. Do not mark them error: that hid jobs from cron and required
        a manual Restart after every container reboot.
        """
        super()._register_hook()
        try:
            self.env.cr.execute(
                "SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'ai_scrape_job')"
            )
            if not self.env.cr.fetchone()[0]:
                return
            interrupted = self.search([("state", "in", ("queued", "running"))])
            if interrupted:
                _logger.warning(
                    "Requeuing %s scrape job(s) interrupted by server restart (cron will reclaim): %s",
                    len(interrupted), interrupted.ids,
                )
                interrupted.write({
                    "state": "queued",
                    "cancel_requested": False,
                })
            else:
                _logger.info("ai.scrape.job boot hook: no interrupted queued/running jobs")
        except Exception:
            _logger.exception("ai.scrape.job boot hook failed; continuing registry load")

    @api.model
    def _spawn_background_worker(self, job_id, db_name=None):
        """Start the daemon worker for job_id if one is not already alive.

        Returns True if a new thread was started, False if a live worker
        already owns this job. Does not capture the request cursor/env.
        """
        if _worker_thread_alive(job_id):
            _logger.info("Worker thread already alive for scrape job %s; not spawning another", job_id)
            return False

        db_name = db_name or self.env.cr.dbname

        def _target():
            try:
                _logger.warning("========== BACKGROUND WORKER THREAD ENTERED for job %s ==========", job_id)
                print("========== BACKGROUND WORKER THREAD ENTERED for job %s ==========" % job_id, file=sys.stderr, flush=True)
                import importlib
                mod = importlib.import_module("odoo.addons.ai_lead_gen.models.scrape_job")
                JobModel = getattr(mod, "AiScrapeJob")
                JobModel._run_job_async(None, db_name, job_id)
            except Exception as e:
                _logger.exception("Failed to start background worker for job %s: %s", job_id, e)
                try:
                    import odoo
                    registry = odoo.registry(db_name)
                    with registry.cursor() as cr:
                        env = api.Environment(cr, odoo.SUPERUSER_ID, {})
                        failed = env["ai.scrape.job"].browse(job_id)
                        if failed.exists() and failed.state in ("queued", "running"):
                            failed.write({
                                "state": "error",
                                "error_message": "Failed to start background worker: %s" % e,
                            })
                            env["ai.scrape.job.log"].create({
                                "job_id": job_id,
                                "message": "[SCRAPE] Failed to start background worker: %s" % e,
                            })
                        cr.commit()
                except Exception:
                    _logger.exception("Failed to persist worker-start error for job %s", job_id)

        thread = threading.Thread(target=_target, name="ai_scrape_job_%s" % job_id, daemon=True)
        with _WORKER_THREADS_LOCK:
            existing = _WORKER_THREADS.get(job_id)
            if existing is not None and existing.is_alive():
                return False
            _WORKER_THREADS[job_id] = thread
            thread.start()
        return True

    def action_start(self):
        _logger.warning("========== ACTION_START CALLED ==========")
        print("========== ACTION_START CALLED ==========", file=sys.stderr, flush=True)
        for job in self:
            _logger.warning("========== START REQUEST for SCRAPE JOB %s ==========", job.id)
            print("========== START REQUEST for SCRAPE JOB %s ==========" % job.id, file=sys.stderr, flush=True)
            try:
                # Row lock prevents concurrent start requests from launching duplicate workers.
                self.env.cr.execute(
                    "SELECT state FROM ai_scrape_job WHERE id = %s FOR UPDATE",
                    [job.id],
                )
                row = self.env.cr.fetchone()
                current_state = row[0] if row else job.state
                if current_state in ("queued", "running"):
                    raise UserError("This scrape job is already running. Please wait for it to finish.")

                job._safe_write({
                    "state": "queued",
                    "cancel_requested": False,
                    "error_message": False,
                })
                job._log("[SCRAPE] ACTION_START: Job queued by user action.")

                db_name = self.env.cr.dbname
                job_id = job.id

                # Commit the current request transaction so the queued state is
                # durably persisted and any row-level locks are released before
                # launching the background worker. This avoids the serialization
                # race where the background thread immediately touches the same
                # row while the request transaction is still uncommitted.
                try:
                    self.env.cr.commit()
                except Exception as e:
                    _logger.exception("Failed to commit transaction after queuing job %s: %s", job.id, e)
                    try:
                        job._safe_write({"state": "error", "error_message": str(e)})
                        job._log(f"[SCRAPE] ACTION_START ERROR: {e}")
                    except Exception:
                        _logger.exception("Failed to persist error state for job %s after commit failure", job.id)
                    return

                self._spawn_background_worker(job_id, db_name=db_name)

            except UserError:
                raise
            except Exception as exc:
                _logger.exception("Error while starting scrape job %s", job.id)
                job._safe_write({
                    "state": "error",
                    "error_message": str(exc),
                })
                job._log(f"[SCRAPE] ACTION_START ERROR: {exc}")
        return True

    def action_cancel(self):
        for job in self:
            job.write({"cancel_requested": True})
            job._log("Cancel requested by user.")
        return True

    def action_pause(self):
        self.write({"state": "paused"})

    def action_resume(self):
        return self.action_start()

    def action_view_leads(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("ai_lead_gen.action_crm_lead_ai_ranked")
        action["domain"] = [("type", "=", "opportunity"), ("ai_scrape_job_id", "=", self.id)]
        action["context"] = {
            "default_ai_scrape_job_id": self.id,
            "search_default_hot": False,
            "search_default_warm": False,
            "search_default_group_band": False,
        }
        return action

    @api.model
    def _cron_reclaim_jobs(self, jobs_per_run=5):
        """Spawn workers for queued/running jobs that have no live thread."""
        pending = self.search(
            [("state", "in", ("queued", "running"))],
            limit=jobs_per_run,
            order="id asc",
        )
        if not pending:
            _logger.info("AI Lead Gen cron: no queued/running jobs")
            return 0

        db_name = self.env.cr.dbname
        reclaimed = 0
        for job in pending:
            if _worker_thread_alive(job.id):
                _logger.info(
                    "AI Lead Gen cron: job %s is %s with a live worker; leaving it",
                    job.id, job.state,
                )
                continue
            _logger.warning(
                "AI Lead Gen cron: reclaiming job %s (state=%s, no live worker)",
                job.id, job.state,
            )
            job._log("[SCRAPE] Cron watchdog reclaiming job (no live worker).")
            if self._spawn_background_worker(job.id, db_name=db_name):
                reclaimed += 1
        return reclaimed

    @api.model
    def _cron_run_pending_jobs(self, jobs_per_run=5, pages_per_job_per_tick=1):
        """Cron watchdog: execute pending scrape jobs that have no live worker.

        action_start() still starts the daemon thread immediately. This tick
        is the safety net when that thread died (import error, exception,
        container restart after boot hook requeued the row). It never
        double-starts a job whose thread is still alive.
        """
        _logger.info("=== AI LEAD GEN CRON STARTED ===")
        print("=== AI LEAD GEN CRON STARTED ===", file=sys.stderr, flush=True)
        try:
            cr = self.env.cr
            closed = bool(
                getattr(cr, "closed", False)
                or getattr(getattr(cr, "connection", None), "closed", False)
            )
            if closed:
                _logger.warning("Cron request cursor is closed; opening a fresh cursor for this tick")
                import odoo
                db_name = getattr(cr, "dbname", None) or "odoo"
                registry = odoo.registry(db_name)
                with registry.cursor() as new_cr:
                    env = api.Environment(new_cr, odoo.SUPERUSER_ID, {})
                    reclaimed = env["ai.scrape.job"]._cron_reclaim_jobs(jobs_per_run)
                    new_cr.commit()
            else:
                reclaimed = self._cron_reclaim_jobs(jobs_per_run)
            _logger.info("=== AI LEAD GEN CRON FINISHED (reclaimed=%s) ===", reclaimed)
            print("=== AI LEAD GEN CRON FINISHED (reclaimed=%s) ===" % reclaimed, file=sys.stderr, flush=True)
            return True
        except Exception:
            _logger.exception("=== AI LEAD GEN CRON FAILED ===")
            return False


class AiScrapeJobLog(models.Model):
    _name = "ai.scrape.job.log"
    _description = "AI Scrape Job Progress Log Line"
    _order = "id desc"

    job_id = fields.Many2one("ai.scrape.job", required=True, ondelete="cascade")
    message = fields.Char(required=True)
    create_date = fields.Datetime(readonly=True)
