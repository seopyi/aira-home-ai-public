"""Disposable journal UI backend. Never starts voice, alarms, or the production DB."""
import os
import tempfile
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn

folder = tempfile.TemporaryDirectory(prefix='aria-journal-ui-')
os.environ['DB_PATH'] = str(Path(folder.name) / 'journal.db')
os.environ['DATABASE_URL'] = ''

from aria_core.db.bootstrap import init_db
from aria_core.db.lifelog import add_exercise
from aria_core.db.sleep_log import record_wake
from aria_core.db.calendar import add_water_log
from apps.server.api_router import api_router
from apps.server.reflections_api import router
from apps.server.web_dashboard import WEB_DIR, dashboard_html

init_db()
record_wake('default', wake_at='2026-11-09T08:00:00')
add_exercise('default', '산책', 25, recorded_at='2026-11-09T19:00:00')
add_water_log('default', '2026-11-09T12:00:00', amount_ml=500)

app = FastAPI()
app.include_router(router)
app.include_router(api_router)
app.mount('/web-assets', StaticFiles(directory=WEB_DIR))
fail_save = False
delay_save = 0


class Mode(BaseModel):
    fail: bool = False
    delay: float = 0


@app.post('/__test__/save-mode')
def mode(body: Mode):
    global fail_save, delay_save
    fail_save, delay_save = body.fail, body.delay
    return {'ok': True}


@app.middleware('http')
async def simulate_connection(request, call_next):
    if request.method == 'PUT' and request.url.path.startswith('/api/reflections'):
        if fail_save:
            return JSONResponse(status_code=503, content={'detail': 'test connection failure'})
        if delay_save:
            import asyncio
            await asyncio.sleep(delay_save)
    return await call_next(request)


@app.get('/web', response_class=HTMLResponse)
def web():
    return dashboard_html()


if __name__ == '__main__':
    try:
        uvicorn.run(app, host='127.0.0.1', port=8009, log_level='warning')
    finally:
        folder.cleanup()
