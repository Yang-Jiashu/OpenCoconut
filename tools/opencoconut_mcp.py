"""CPM-o Desktop entry point. Its grant and tool set stay separate from Codex."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plugins.opencoconut.server import main

if __name__ == '__main__':
    main(desktop=True)
