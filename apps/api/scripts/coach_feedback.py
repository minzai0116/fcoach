"""Receive COACH톡 feedback on the Mac and read it from the same computer."""

import argparse
import asyncio
from contextlib import asynccontextmanager, closing, suppress
from datetime import datetime, timedelta
import hmac
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
from time import time
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
import uvicorn

from app.services.scout_feedback import COUNT_DAYS, FEEDBACK_PATH, QUESTION_DAYS, FeedbackEvent


_STATE_DIR = Path.home() / '.config' / 'fcoach-production' / 'coach-feedback'
_KST = ZoneInfo('Asia/Seoul')
_MAX_BODY_BYTES = 8192
_SCHEMA = """
CREATE TABLE IF NOT EXISTS counts (
    day TEXT NOT NULL, category TEXT NOT NULL, outcome TEXT NOT NULL, total INTEGER NOT NULL,
    PRIMARY KEY (day, category, outcome)
);
CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY, received_at INTEGER NOT NULL, category TEXT NOT NULL,
    outcome TEXT NOT NULL, question TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS questions_received_at ON questions(received_at);
"""


def _db(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=1)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA secure_delete = ON')
    return connection


def initialize(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(_db(path)) as connection:
        connection.executescript(_SCHEMA)
    path.chmod(0o600)


def _cutoffs(now: int) -> tuple[str, int]:
    oldest_day = datetime.fromtimestamp(now, _KST).date() - timedelta(days=COUNT_DAYS - 1)
    return oldest_day.isoformat(), now - QUESTION_DAYS * 86400


def prune(path: Path, now: int) -> None:
    oldest_day, oldest_question = _cutoffs(now)
    with closing(_db(path)) as connection, connection:
        connection.execute('DELETE FROM counts WHERE day < ?', (oldest_day,))
        connection.execute('DELETE FROM questions WHERE received_at <= ?', (oldest_question,))


def record(path: Path, event: FeedbackEvent, now: int) -> None:
    day = datetime.fromtimestamp(now, _KST).date().isoformat()
    with closing(_db(path)) as connection, connection:
        connection.execute(
            'INSERT INTO counts VALUES (?, ?, ?, 1) '
            'ON CONFLICT (day, category, outcome) DO UPDATE SET total = total + 1',
            (day, event.category, event.outcome),
        )
        if event.question is not None:
            connection.execute(
                'INSERT INTO questions (received_at, category, outcome, question) VALUES (?, ?, ?, ?)',
                (now, event.category, event.outcome, event.question),
            )


def report(path: Path, now: int, limit: int, *, since: int | None = None) -> dict:
    oldest_day, oldest_question = _cutoffs(now)
    if since is not None:
        oldest_question = max(oldest_question, since)
    with closing(_db(path)) as connection:
        counts = connection.execute(
            'SELECT category, outcome, SUM(total) AS count FROM counts WHERE day >= ? '
            'GROUP BY category, outcome ORDER BY count DESC, category, outcome', (oldest_day,),
        ) if since is None else connection.execute(
            'SELECT category, outcome, COUNT(*) AS count FROM questions WHERE received_at > ? '
            'GROUP BY category, outcome ORDER BY count DESC, category, outcome', (oldest_question,))
        questions = connection.execute(
            'SELECT received_at, category, outcome, question FROM questions WHERE received_at > ? '
            'ORDER BY received_at DESC, id DESC LIMIT ?', (oldest_question, limit),
        )
        return {
            'since': datetime.fromtimestamp(oldest_question, _KST).isoformat(),
            'counts_scope': 'all_requests_30_days' if since is None else 'shared_questions_since_deployment',
            'total_questions': connection.execute('SELECT COUNT(*) FROM questions WHERE received_at > ?',
                                                  (oldest_question,)).fetchone()[0],
            'counts': [dict(row) for row in counts],
            'questions': [{**dict(row), 'received_at': datetime.fromtimestamp(row['received_at'], _KST).isoformat()}
                          for row in questions],
        }


def deployment_boundary(state_dir: Path) -> dict | None:
    path = state_dir / 'latest-deployment.json'
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    if type(data.get('at')) is not int or not re.fullmatch(r'[a-f0-9]{7,40}', data.get('commit', '')):
        raise ValueError('Invalid deployment boundary')
    return data


def _timestamp(text: str) -> int:
    try:
        value = datetime.fromisoformat(text)
        if value.utcoffset() is None:
            raise ValueError
        return int(value.timestamp())
    except ValueError:
        raise argparse.ArgumentTypeError('조회 시작 시각은 시간대가 포함된 ISO 날짜로 적어주세요.') from None


def create_receiver(path: Path, key: str, recap_dispatcher=None) -> FastAPI:
    expected = f'Bearer {key}'.encode()

    async def prune_hourly():
        while True:
            await asyncio.sleep(3600)
            await run_in_threadpool(prune, path, int(time()))

    @asynccontextmanager
    async def lifespan(_app):
        initialize(path)
        prune(path, int(time()))
        task = asyncio.create_task(prune_hourly())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            if recap_dispatcher is not None:
                await run_in_threadpool(recap_dispatcher.close)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.post(FEEDBACK_PATH, status_code=204)
    async def receive(request: Request) -> Response:
        if not hmac.compare_digest(request.headers.get('authorization', '').encode(), expected):
            raise HTTPException(401, 'Unauthorized')
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > _MAX_BODY_BYTES:
                raise HTTPException(413, 'Feedback too large')
            body.extend(chunk)
        try:
            event = FeedbackEvent.model_validate_json(body)
        except ValidationError:
            raise HTTPException(400, 'Invalid feedback') from None
        await run_in_threadpool(record, path, event, int(time()))
        return Response(status_code=204, headers={'Cache-Control': 'no-store'})

    if recap_dispatcher is not None:
        from scripts.recap_receiver import recap_router
        app.include_router(recap_router(key, recap_dispatcher))
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, default=_STATE_DIR)
    commands = parser.add_subparsers(dest='command', required=True)
    serve = commands.add_parser('serve')
    serve.add_argument('--port', type=int, default=8769)
    read = commands.add_parser('report')
    read.add_argument('--limit', type=int, default=100000)
    window = read.add_mutually_exclusive_group()
    window.add_argument('--since', type=_timestamp)
    window.add_argument('--all', action='store_true', help='배포 기준을 적용하지 않고 보관된 전체 질문 조회')
    mark = commands.add_parser('mark-deployment')
    mark.add_argument('--at', type=_timestamp, required=True)
    mark.add_argument('--commit', required=True)
    args = parser.parse_args()
    os.umask(0o077)
    path = args.state_dir / 'questions.sqlite3'
    if args.command == 'mark-deployment':
        if not re.fullmatch(r'[a-f0-9]{7,40}', args.commit) or args.at > int(time()):
            parser.error('완료된 배포의 시각과 커밋을 입력해주세요.')
        args.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        boundary = args.state_dir / 'latest-deployment.json'
        temporary = boundary.with_suffix('.tmp')
        temporary.write_text(json.dumps({'at': args.at, 'commit': args.commit}))
        temporary.replace(boundary)
        print('이후 질문 조회는 이 배포가 완료된 시각부터 집계합니다.')
        return
    if args.command == 'report':
        initialize(path)
        boundary = None if args.all else deployment_boundary(args.state_dir)
        since = args.since if args.since is not None else boundary['at'] if boundary else None
        result = report(path, int(time()), max(0, args.limit), since=since)
        if boundary and args.since is None:
            result['deployment'] = boundary
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    key = (args.state_dir / 'receiver.key').read_text().strip()
    if not re.fullmatch(r'[a-f0-9]{64}', key):
        parser.error('Invalid receiver key')
    from scripts.recap_receiver import RecapDispatcher
    publication_key = args.state_dir.parent / 'ranker-publish-key'
    dispatcher = None
    if publication_key.is_file():
        os.environ['HABIT_LAB_SEASON_RECAP_DIR'] = str(args.state_dir.parent / 'season-recap')
        dispatcher = RecapDispatcher('https://api.fcoach.fun/internal/season-recap', publication_key)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    uvicorn.run(create_receiver(path, key, dispatcher), host='127.0.0.1', port=args.port, access_log=False)


if __name__ == '__main__':
    main()
