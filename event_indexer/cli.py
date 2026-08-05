from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from .extract import extract_from_text, extract_from_url
from .llm import enrich_event
from .storage import connect, list_events, save_event, to_json

DEFAULT_DB = "data/agenda-cultural.sqlite"


def image_text(image: str) -> str:
    try:
        output = subprocess.run(["tesseract", image, "stdout", "-l", "por+eng"], capture_output=True, text=True, check=True)
    except FileNotFoundError as exc:
        raise RuntimeError("OCR requer o Tesseract instalado e disponível no PATH. Instale-o e tente novamente.") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(exc.stderr.strip() or "Não foi possível ler a imagem com OCR.") from exc
    return output.stdout


def main() -> None:
    parser = argparse.ArgumentParser(description="Indexa divulgações de eventos culturais em SQLite.")
    parser.add_argument("--db", default=DEFAULT_DB, help=f"Banco SQLite (padrão: {DEFAULT_DB})")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("ingest", help="Lê uma fonte e salva o evento")
    source = ingest.add_mutually_exclusive_group(required=True)
    source.add_argument("--url")
    source.add_argument("--text")
    source.add_argument("--image")
    ingest.add_argument("--llm-off", action="store_true", help="Não chama a LLM, mesmo quando faltarem data ou local")
    commands.add_parser("list", help="Lista eventos cadastrados")
    args = parser.parse_args()
    database = connect(args.db)
    if args.command == "list":
        print(to_json(list_events(database)))
        return
    try:
        if args.url:
            event, source_type = extract_from_url(args.url), "url"
        elif args.image:
            text = image_text(args.image)
            event, source_type = extract_from_text(text), "image"
        else:
            event, source_type = extract_from_text(args.text), "text"
        if args.llm_off:
            event["llm"] = {"status": "disabled", "used": False}
        else:
            event = enrich_event(event, database)
        print(to_json(save_event(database, event, source_type)))
    except RuntimeError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
