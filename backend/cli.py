"""Cross-platform entry point. No third-party Python dependencies."""
import argparse
import sys


def main():
    args = argparse.ArgumentParser(description='OpenCoconut local LaTeX editor')
    args.add_argument('--setup-only', action='store_true', help='install and verify dependencies, then exit')
    args.add_argument('--no-browser', action='store_true', help='print the localhost URL without opening it')
    args.add_argument('--original', action='store_true', help='use the original ZIP without staged updates')
    options = args.parse_args()
    from backend import bootstrap, font_warmup
    try:
        bootstrap.ensure()
    except Exception as error:
        sys.exit(f'Setup failed: {error}\nSee docs/guide.md or docs/guide.en.md for troubleshooting.')
    font_warmup.start(setup=options.setup_only)
    if not options.setup_only:
        from backend import server
        try:
            server.serve(open_browser=not options.no_browser)
        except KeyboardInterrupt:
            pass
