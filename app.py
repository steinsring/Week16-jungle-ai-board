"""Run locally with .venv/bin/python app.py or flask --app app run."""

import os

import click
from dotenv import load_dotenv

from src import create_app
from src.rag import rebuild_index
from src.samples import seed

load_dotenv()
app = create_app()


@app.cli.command("seed")
def seed_command():
    """Insert missing sample threads, then build the retrieval index."""
    click.echo(f"샘플 게시글 {seed()}개 추가")
    reindex()


def reindex():
    from src.errors import AppError

    try:
        click.echo(f"검색 청크 {rebuild_index()}개 색인 완료")
    except AppError as exc:
        raise click.ClickException(exc.message) from exc


app.cli.command("reindex")(reindex)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5050")))
