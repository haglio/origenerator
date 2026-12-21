from __future__ import annotations


def rows_in_gallery_and_trash(db) -> list[dict]:
    return [*db.list_generations(), *(trashed["row"] for trashed in db.list_trashed())]
