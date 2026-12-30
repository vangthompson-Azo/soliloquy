"""Mounts every Soliloquy router under one APIRouter(prefix='/api')."""
from fastapi import APIRouter

from .auth import router as auth_router
from .personas import router as personas_router
from .avatars import router as avatars_router
from .voices_languages import router as vl_router
from .sessions import router as sessions_router
from .billing import router as billing_router
from .community import router as community_router
from .reels import router as reels_router
from .account import router as account_router
from .trial import router as trial_router
from .admin import router as admin_router
from .admin_flags import router as admin_flags_router
from .updates import router as updates_router
from .sitemap import router as sitemap_router
from .data_rights import router as data_rights_router
from .rewards import router as rewards_router
from .helpers import router as helpers_router
from .gifts import router as gifts_router
from .documents import router as documents_router
from .webhooks_resend import router as webhooks_resend_router
from .music import router as music_router


api = APIRouter(prefix="/api")
api.include_router(auth_router)
api.include_router(personas_router)
api.include_router(avatars_router)
api.include_router(vl_router)
api.include_router(sessions_router)
api.include_router(billing_router)
api.include_router(community_router)
api.include_router(reels_router)
api.include_router(account_router)
api.include_router(trial_router)
api.include_router(admin_router)
api.include_router(admin_flags_router)
api.include_router(updates_router)
api.include_router(sitemap_router)
api.include_router(data_rights_router)
api.include_router(rewards_router)
api.include_router(helpers_router)
api.include_router(gifts_router)
api.include_router(documents_router)
api.include_router(webhooks_resend_router)
api.include_router(music_router)
