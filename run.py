"""Stable launcher. The selected payload supplies the CLI and all app code."""
import sys

if __name__ == '__main__':
    if sys.version_info < (3, 9):
        sys.exit('Please install Python 3.9 or newer.')
    import launcher
    root = launcher.ROOT if '--original' in sys.argv else launcher.active(launcher.ROOT)
    sys.path.insert(0, str(root))
    from backend.cli import main
    main()
