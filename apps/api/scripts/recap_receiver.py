"""Bounded, immediate recap collection on the Mac; the scheduled queue remains a fallback."""
from concurrent.futures import ThreadPoolExecutor
import hmac
import logging
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, ValidationError, constr
import requests

from app.services.recap_dispatch import RECAP_REQUEST_PATH
from app.services.recap_period import recap_month
from app.services.season_recap import reports_for, sync_account

_LOG = logging.getLogger(__name__)


class RecapRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    ouid: constr(pattern=r'^[a-zA-Z0-9_-]{8,128}$')
    active: constr(pattern=r'^20\d{2}-(?:0[1-9]|1[0-2])$')


class RecapDispatcher:
    def __init__(self, publication_url: str, key_file: Path):
        self.url = publication_url.rstrip('/')
        self.key = key_file.read_text().strip()
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='recap-now')
        self.pending: set[tuple[str, str]] = set()
        self.lock = Lock()

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)

    def submit(self, job: RecapRequest) -> bool:
        token = (job.ouid, job.active)
        with self.lock:
            if token in self.pending:
                return True
            if len(self.pending) >= 16:
                return False
            self.pending.add(token)
            try:
                self.pool.submit(self._run, job)
            except RuntimeError:
                self.pending.remove(token)
                return False
        return True

    def _run(self, job: RecapRequest):
        started = monotonic()
        collected, last_progress = 0, float('-inf')
        try:
            with requests.Session() as session:
                session.headers['Authorization'] = 'Bearer ' + self.key

                def progress(stage: Literal['collecting', 'summarizing'], count: int):
                    nonlocal last_progress
                    if stage == 'collecting' and monotonic() - last_progress < 2:
                        return
                    last_progress = monotonic()
                    try:
                        reply = session.post(self.url + '/progress', json={**job.model_dump(), 'stage': stage, 'collected': count},
                                             timeout=(1, 3), allow_redirects=False)
                        reply.raise_for_status()
                    except requests.RequestException:
                        pass

                def on_page(count):
                    nonlocal collected
                    collected = count
                    progress('collecting', count)

                progress('collecting', 0)
                sync_account(job.ouid, job.active, on_page)
                progress('summarizing', collected)
                reports = [report for report in reports_for(job.ouid, job.active) if report['matches']]
                reply = session.post(self.url + '/snapshot', json={**job.model_dump(), 'reports': reports},
                                     timeout=(2, 15), allow_redirects=False)
                reply.raise_for_status()
                _LOG.info('Immediate recap published: %s matches in %.2fs', reports[0]['matches'] if reports else 0,
                          monotonic() - started)
        except Exception as error:
            _LOG.warning('Immediate recap failed (%s); scheduled collector will retry', type(error).__name__)
        finally:
            with self.lock:
                self.pending.discard((job.ouid, job.active))


def recap_router(key: str, dispatcher: RecapDispatcher) -> APIRouter:
    router = APIRouter()
    expected = ('Bearer ' + key).encode()

    @router.post(RECAP_REQUEST_PATH)
    async def request_recap(request: Request):
        if not hmac.compare_digest(request.headers.get('authorization', '').encode(), expected):
            raise HTTPException(401, 'Unauthorized')
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 1024:
                raise HTTPException(413, 'Request too large')
            body.extend(chunk)
        try:
            job = RecapRequest.model_validate_json(body)
        except ValidationError:
            raise HTTPException(400, 'Invalid recap request') from None
        if job.active != recap_month():
            raise HTTPException(400, 'Recap window is closed')
        if not dispatcher.submit(job):
            return Response(status_code=429, headers={'Retry-After': '15', 'Cache-Control': 'no-store'})
        return Response(status_code=202, headers={'Cache-Control': 'no-store'})

    return router
