from fastapi import APIRouter

from app.api.v1 import (
    admin,
    admin_cms,
    app_config,
    catalog,
    challenges,
    content,
    economy,
    events,
    feed,
    friends,
    games,
    leaderboards,
    matches,
    matchmaking,
    me,
    moments,
    reports,
    runtime_config,
)

api_router = APIRouter(prefix="/v1")
api_router.include_router(app_config.router)
api_router.include_router(feed.router)
api_router.include_router(moments.router)
api_router.include_router(games.router)
api_router.include_router(me.router)
api_router.include_router(friends.router)
api_router.include_router(challenges.router)
api_router.include_router(matchmaking.router)
api_router.include_router(matches.router)
api_router.include_router(leaderboards.router)
api_router.include_router(reports.router)
api_router.include_router(admin.router)
api_router.include_router(admin_cms.router)
api_router.include_router(runtime_config.router)
api_router.include_router(catalog.router)
api_router.include_router(content.router)
api_router.include_router(events.router)
api_router.include_router(economy.router)
api_router.include_router(economy.webhook_router)
