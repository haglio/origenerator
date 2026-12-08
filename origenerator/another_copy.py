from __future__ import annotations

import sys

from app_support.one_copy import ANOTHER_COPY_RUNS

from origenerator.single_instance import Copies


def main(*, copies: Copies | None = None) -> int:
    if copies is None:
        from origenerator.config import LIBRARY_STATE_DIR  # noqa: PLC0415

        copies = Copies(LIBRARY_STATE_DIR)
    return ANOTHER_COPY_RUNS if copies.one_holds_the_library() else 0


if __name__ == "__main__":
    sys.exit(main())
