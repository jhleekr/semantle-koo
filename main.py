import asyncio
from fastapi import Depends, FastAPI, Request, BackgroundTasks
from fastapi.concurrency import asynccontextmanager, run_in_threadpool
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session
import pickle
import random
from fastapi.staticfiles import StaticFiles
import os
import logging
from datetime import datetime
from pytz import timezone

import word2vec
from process_similar import get_nearest
import crud
from database import engine, SessionLocal, Base

KST = timezone("Asia/Seoul")

Base.metadata.create_all(bind=engine)


@asynccontextmanager
async def lifespan(app: FastAPI):
    gunicorn_logger.info("Lifespan")
    task = asyncio.create_task(queue_update())
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, lifespan=lifespan)
gunicorn_logger = logging.getLogger("gunicorn.error")

with open("data/valid_nearest.dat", "rb") as f:
    valid_nearest_words, valid_nearest_vecs = pickle.load(f)

with open("data/secrets.txt", "r", encoding="utf-8") as f:
    words = [l.strip() for l in f.readlines()]

app.mount("/static", StaticFiles(directory="xstatic"), name="static")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


async def queue_update():
    gunicorn_logger.info("[UPDATER] Main Loop Started")
    while True:
        gunicorn_logger.info("[UPDATER] Creating update task")
        await run_in_threadpool(lambda: deletedb())
        gunicorn_logger.info("[UPDATER] Created update task")
        await asyncio.sleep(1200)


def deletedb():
    with SessionLocal() as db:
        dat = crud.d_all(db)
        for d in dat:
            if (
                datetime.now(tz=KST)
                - (d.timestamp if d.timestamp.tzinfo else KST.localize(d.timestamp))
            ).total_seconds() > 45000:
                sid, data = d.sid, d.data
                crud.d_delete(db, sid)
                if os.path.exists(f"data/near/{data}.dat"):
                    os.remove(f"data/near/{data}.dat")
                gunicorn_logger.info(f"[UPDATER] Session {sid} Deleted")


@app.get("/")
def root():
    return RedirectResponse("/static/select.html")


@app.get("/start")
def start(
    request: Request, background_tasks: BackgroundTasks, db: Session = Depends(get_db)
):
    hdr = request.headers
    sid = None
    if "word-sess" in hdr:
        sid = hdr["word-sess"]
        if not crud.d_get(db, sid):
            sid = None
    if not sid:
        sid = crud.d_new(db)
        w = random.choice(words)
        crud.d_modify(db, sid, w)
        gunicorn_logger.info(f"[{sid}] Session Generated")
    ans = crud.d_get(db, sid).data
    nearests = get_nearest(
        ans, ans, valid_nearest_words, valid_nearest_vecs
    )  # just generate
    return JSONResponse({"sess": sid})


@app.get("/check")
def start(request: Request, db: Session = Depends(get_db)):
    hdr = request.headers
    sid = None
    if "word-sess" in hdr:
        sid = hdr["word-sess"]
        if not crud.d_get(db, sid):
            sid = None
    if not sid:
        return JSONResponse({"error": "unknown"}, status_code=404)
    return JSONResponse({"sess": sid})


@app.get("/guess")
def get_guess(request: Request, word: str, db: Session = Depends(get_db)):
    hdr = request.headers
    sid = None
    if "word-sess" in hdr:
        sid = hdr["word-sess"]
        if not crud.d_get(db, sid):
            sid = None
    if not sid:
        return JSONResponse({"error": "unknown"}, status_code=404)
    ans = crud.d_get(db, sid).data
    nearests = get_nearest(ans, ans, valid_nearest_words, valid_nearest_vecs)
    if ans.lower() == word.lower():
        word = ans
    rtn = {"guess": word}
    # check most similar
    if word in nearests:
        rtn["sim"] = nearests[word][1]
        rtn["rank"] = nearests[word][0]
    else:
        try:
            rtn["sim"] = word2vec.similarity(ans, word)
            rtn["rank"] = "1000위 이상"
        except KeyError:
            return JSONResponse({"error": "unknown"}, status_code=404)
    return JSONResponse(rtn)


@app.get("/similarity")
def get_similarity(request: Request, db: Session = Depends(get_db)):
    hdr = request.headers
    sid = None
    if "word-sess" in hdr:
        sid = hdr["word-sess"]
        if not crud.d_get(db, sid):
            sid = None
    if not sid:
        return JSONResponse({"error": "unknown"}, status_code=404)
    ans = crud.d_get(db, sid).data
    nearests = get_nearest(ans, ans, valid_nearest_words, valid_nearest_vecs)
    nearest_dists = sorted([v[1] for v in nearests.values()])
    return JSONResponse(
        {
            "top": nearest_dists[-2],
            "top10": nearest_dists[-11],
            "rest": nearest_dists[0],
        }
    )


@app.get("/giveup")
def giveup(request: Request, db: Session = Depends(get_db)):
    hdr = request.headers
    sid = None
    if "word-sess" in hdr:
        sid = hdr["word-sess"]
        if not crud.d_get(db, sid):
            sid = None
    if not sid:
        return JSONResponse({"error": "unknown"}, status_code=404)
    ans = crud.d_get(db, sid).data
    return JSONResponse({"word": ans})


@app.get("/near1k")
def near1k(request: Request, db: Session = Depends(get_db)):
    hdr = request.headers
    sid = None
    if "word-sess" in hdr:
        sid = hdr["word-sess"]
        if not crud.d_get(db, sid):
            sid = None
    if not sid:
        return JSONResponse({"error": "unknown"}, status_code=404)
    ans = crud.d_get(db, sid).data
    return JSONResponse(get_nearest(ans, ans, valid_nearest_words, valid_nearest_vecs))


@app.get("/favicon.ico")
def favicon():
    return RedirectResponse(
        "https://www.bfy.kr/files/2020/08/cropped-BFY_LOGO_BIG-32x32.png"
    )
