from __future__ import annotations

import os
from contextlib import asynccontextmanager, contextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, model_validator

from .extract import extract_from_text, extract_from_url
from .llm import enrich_event
from .storage import connect, get_event, list_events, save_event


DEFAULT_DB = "data/agenda-cultural.sqlite"


class EventInput(BaseModel):
    source_type: Literal["text", "url"] = Field(description="Tipo da divulgação recebida.")
    source: str = Field(min_length=1, max_length=100_000, description="Texto da divulgação ou URL pública.")
    llm_off: bool = Field(default=False, description="Desativa a LLM apenas nesta solicitação.")

    @model_validator(mode="after")
    def validate_url(self) -> "EventInput":
        if self.source_type == "url" and not self.source.startswith(("https://", "http://")):
            raise ValueError("URLs devem começar com http:// ou https://")
        return self


def _cors_origins(environment: str) -> list[str]:
    configured = [item.strip() for item in os.getenv("AGENDA_CORS_ORIGINS", "").split(",") if item.strip()]
    return configured or (["*"] if environment == "development" else [])


@contextmanager
def database_connection(path: str):
    database = connect(path)
    try:
        yield database
    finally:
        database.close()


def create_app(database_path: str | None = None) -> FastAPI:
    environment = os.getenv("AGENDA_ENV", "development").lower()
    db_path = database_path or os.getenv("AGENDA_DB", DEFAULT_DB)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        # Cria/migra o banco no boot para falhar cedo se o volume não for gravável.
        connect(db_path).close()
        yield

    app = FastAPI(
        title="Agenda Cultural API",
        version="0.2.0",
        description="Indexação e consulta de eventos culturais.",
        lifespan=lifespan,
        docs_url="/docs" if environment == "development" else None,
        redoc_url=None,
    )
    origins = _cors_origins(environment)
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"], allow_headers=["Content-Type"], max_age=600)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "environment": environment}

    @app.get("/events")
    def events() -> list[dict]:
        with database_connection(db_path) as database:
            return list_events(database)

    @app.get("/events/{event_id}")
    def event_by_id(event_id: int) -> dict:
        with database_connection(db_path) as database:
            event = get_event(database, event_id)
        if event is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evento não encontrado.")
        return event

    @app.post("/events", status_code=status.HTTP_201_CREATED)
    def create_event(payload: EventInput) -> dict:
        try:
            event = extract_from_text(payload.source) if payload.source_type == "text" else extract_from_url(payload.source)
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Não foi possível ler a fonte: {exc}") from exc
        with database_connection(db_path) as database:
            if payload.llm_off:
                event["llm"] = {"status": "disabled", "used": False}
            else:
                event = enrich_event(event, database)
            return save_event(database, event, payload.source_type)

    return app


app = create_app()


def run() -> None:
    import uvicorn

    uvicorn.run("event_indexer.api:app", host="127.0.0.1", port=8000, reload=os.getenv("AGENDA_ENV", "development") == "development")
