from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.routers import agent, health, mock_supplier, offcuts, orders, printing

app = FastAPI(title="Minim Perca API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

for module in (health, orders, agent, offcuts, printing, mock_supplier):
    app.include_router(module.router)
