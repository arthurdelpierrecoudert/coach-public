from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.api.routes.sync import router as sync_router
from app.api.routes.activities import router as activities_router
from app.api.routes.summary import router as summary_router
from app.api.routes.chat import router as chat_router
from app.api.routes.training import router as training_router
from app.api.routes.predictions import router as predictions_router
from app.api.routes.me import router as me_router
from app.api.routes.feedback import router as feedback_router
from app.api.routes.pageviews import router as pageviews_router
from app.api.routes.preferences import router as preferences_router
from app.api.routes.admin_analytics import router as admin_analytics_router

app = FastAPI(title="Running Coach API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(sync_router)
app.include_router(activities_router)
app.include_router(summary_router)
app.include_router(chat_router)
app.include_router(training_router)
app.include_router(predictions_router)
app.include_router(me_router)
app.include_router(feedback_router)
app.include_router(pageviews_router)
app.include_router(preferences_router)
app.include_router(admin_analytics_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}
