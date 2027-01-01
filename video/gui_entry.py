from __future__ import annotations

import sys

from video.launcher_utils import build_missing_streamlit_message


def main() -> int:
    try:
        from video.gui.app import main as streamlit_main
    except ModuleNotFoundError as exc:
        if exc.name == "streamlit":
            print(build_missing_streamlit_message("video.gui_entry"), file=sys.stderr)
            return 1
        raise
    streamlit_main()
    return 0


if __name__ == "__main__":
    # Streamlit must finish registering dialog fragments after a successful run.
    exit_code = main()
    if exit_code:
        raise SystemExit(exit_code)
